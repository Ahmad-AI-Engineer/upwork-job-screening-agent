"""Connection to Hive Mind (the agent's memory) over MCP.

Login is OAuth 2.0 with PKCE. The first run opens a browser for a Zoho sign-in;
the tokens are then saved in .secrets/ and refreshed automatically, so later
runs (and the server) need no browser.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)

from app.config import BASE_DIR

logger = logging.getLogger("hivemind")

HIVEMIND_MCP_URL = os.getenv("HIVEMIND_MCP_URL", "https://hivemind-mcp.axm.app/mcp")
TOKEN_CACHE_PATH = Path(
    os.getenv("HIVEMIND_TOKEN_CACHE_PATH", BASE_DIR / ".secrets" / "hivemind_tokens.json")
)
REDIRECT_PORT = int(os.getenv("HIVEMIND_REDIRECT_PORT", "8766"))
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
CALLBACK_TIMEOUT_SECONDS = 300
TOKEN_REFRESH_MARGIN_SECONDS = 300
# A browser opens only where a person asked for one, which is scripts/hivemind_check.py.
# The agent serves many requests, and a sign-in tab per request buries the desktop.
ALLOW_BROWSER = os.getenv("HIVEMIND_ALLOW_BROWSER", "").strip().lower() in ("1", "true", "yes")


class HivemindAuthRequired(RuntimeError):
    """No usable token and no browser to sign in with."""


class FileTokenStorage(TokenStorage):
    """Keeps tokens in a JSON file and forces a refresh shortly before they expire.

    The MCP SDK does not persist the expiry, so a stored token would otherwise look
    valid forever and only fail with a 401 on use.
    """

    def __init__(self, path: Path):
        self._path = path
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict:
        try:
            return json.loads(self._path.read_text())
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}

    def _save(self, data: dict) -> None:
        self._path.write_text(json.dumps(data, indent=2))

    async def get_tokens(self) -> OAuthToken | None:
        data = self._load()
        if not data.get("tokens"):
            return None
        token = OAuthToken.model_validate(data["tokens"])
        expires_at = data.get("expires_at")
        if expires_at and token.refresh_token:
            if float(expires_at) - time.time() <= TOKEN_REFRESH_MARGIN_SECONDS:
                token.access_token = ""  # makes the SDK use the refresh token
        return token

    async def set_tokens(self, tokens: OAuthToken) -> None:
        data = self._load()
        data["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        if tokens.expires_in:
            data["expires_at"] = time.time() + float(tokens.expires_in)
        self._save(data)
        logger.info("Stored Hive Mind token (expires_in=%s)", tokens.expires_in)

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = self._load().get("client_info")
        return OAuthClientInformationFull.model_validate(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        data = self._load()
        data["client_info"] = client_info.model_dump(mode="json", exclude_none=True)
        self._save(data)


@dataclass
class _Callback:
    code: str | None = None
    state: str | None = None
    error: str | None = None
    iss: str | None = None


def _wait_for_callback() -> _Callback:
    """Run a one-shot local web server that catches the browser redirect after sign-in."""
    import http.server

    result = _Callback()
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            if not parsed.path.startswith("/callback"):
                self.send_response(204)
                self.end_headers()
                return
            qs = parse_qs(parsed.query)
            result.code = qs.get("code", [None])[0]
            result.state = qs.get("state", [None])[0]
            result.error = qs.get("error", [None])[0]
            result.iss = qs.get("iss", [None])[0]
            message = (
                f"Sign-in failed: {result.error}" if result.error
                else "Hive Mind connected. You can close this tab."
            )
            body = (
                "<!DOCTYPE html><html><body style='font-family:sans-serif;"
                f"text-align:center;padding:50px'><h2>{message}</h2></body></html>"
            ).encode()
            self.send_response(400 if result.error else 200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler)
    server.timeout = 0.5

    def serve():
        while not done.is_set():
            server.handle_request()

    threading.Thread(target=serve, daemon=True).start()
    done.wait(timeout=CALLBACK_TIMEOUT_SECONDS)
    server.server_close()
    return result


async def _redirect_handler(auth_url: str) -> None:
    if not ALLOW_BROWSER:
        raise HivemindAuthRequired(
            f"Hive Mind sign-in needed. Token file: {TOKEN_CACHE_PATH}. "
            "Run scripts/hivemind_check.py on a machine with a browser to sign in once."
        )
    logger.info("Opening the browser for the Hive Mind (Zoho) sign-in")
    logger.info("If it does not open, visit: %s", auth_url)
    webbrowser.open(auth_url)


async def _callback_handler() -> AuthorizationCodeResult:
    result = await asyncio.to_thread(_wait_for_callback)
    if result.error or not result.code:
        raise RuntimeError(f"Hive Mind sign-in failed: {result.error or 'no code received'}")
    return AuthorizationCodeResult(code=result.code, state=result.state, iss=result.iss)


def build_oauth_provider() -> OAuthClientProvider:
    return OAuthClientProvider(
        server_url=HIVEMIND_MCP_URL,
        client_metadata=OAuthClientMetadata(
            client_name="Upwork Job Agent",
            redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
            scope="memory",
        ),
        storage=FileTokenStorage(TOKEN_CACHE_PATH),
        redirect_handler=_redirect_handler,
        callback_handler=_callback_handler,
    )


@asynccontextmanager
async def hivemind_session():
    """An initialized MCP session with Hive Mind."""
    # The SDK's own defaults are already 30s to connect and 300s to read, which is
    # more patient than anything worth setting here; a connect timeout to
    # hivemind-mcp.axm.app is this network, not this setting.
    http_client = create_mcp_http_client(auth=build_oauth_provider())
    async with http_client:
        async with streamable_http_client(HIVEMIND_MCP_URL, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
