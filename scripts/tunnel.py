"""Keep a Cloudflare tunnel up in front of the agent, and write its URL where others can read it.

Cloudflare hands out a quick tunnel from api.trycloudflare.com, which from this
network answers in about six seconds while cloudflared gives up waiting at five.
Registration therefore fails most of the time, and succeeds only when the API
happens to be quick. Retrying is what makes it usable: a failed attempt costs
seconds, and one success lasts until the process dies.

A quick tunnel's URL is also new every time, so it is written to data/tunnel_url.txt
as soon as it is known. Anything that needs to know where the agent is (and anyone
who has to tell Odoo) reads that file instead of the terminal.

    .venv\\Scripts\\python scripts\\tunnel.py
    .venv\\Scripts\\python scripts\\tunnel.py --port 8000 --once

Stop it with Ctrl-C; the tunnel goes with it.
"""
from __future__ import annotations

import argparse
import logging
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from queue import Empty, Queue

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import BASE_DIR  # noqa: E402

logger = logging.getLogger("tunnel")

URL_PATH = BASE_DIR / "data" / "tunnel_url.txt"
# The assigned hostname always has several words in it; api.trycloudflare.com is the
# registration endpoint and must not be mistaken for the tunnel.
URL_PATTERN = re.compile(r"https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com")

REGISTER_TIMEOUT = 25.0   # how long to wait for a URL before calling the attempt dead
RETRY_DELAY = 3.0         # between failed registrations
RESTART_DELAY = 5.0       # after a tunnel that had been working drops


def _drain(stream, queue: Queue) -> None:
    """Feed cloudflared's output to the main thread, which cannot block on a read."""
    for line in iter(stream.readline, ""):
        queue.put(line)
    stream.close()


def start_tunnel(port: int) -> tuple[subprocess.Popen, Queue]:
    process = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, encoding="utf-8", errors="replace",
    )
    queue: Queue = Queue()
    threading.Thread(target=_drain, args=(process.stdout, queue), daemon=True).start()
    return process, queue


def await_url(queue: Queue, deadline: float) -> str | None:
    """Read cloudflared's output until it names the tunnel, or the deadline passes."""
    while time.time() < deadline:
        try:
            line = queue.get(timeout=0.5)
        except Empty:
            continue
        found = URL_PATTERN.search(line)
        if found:
            return found.group(0)
        if "failed to request quick Tunnel" in line:
            return None
    return None


def race_for_tunnel(port: int, runners: int) -> tuple[subprocess.Popen, Queue, str] | None:
    """Ask for several tunnels at once and keep the first one Cloudflare grants.

    Registration succeeds only when the API happens to answer inside cloudflared's
    five-second patience, so asking once and waiting is slow going. Asking several
    times at once turns a long wait into a short one; the losers are shut down as
    soon as there is a winner, and an unused quick tunnel costs nothing.
    """
    started = [start_tunnel(port) for _ in range(runners)]
    deadline = time.time() + REGISTER_TIMEOUT
    pending = list(enumerate(started))

    while pending and time.time() < deadline:
        for index, (process, queue) in list(pending):
            try:
                line = queue.get(timeout=0.2)
            except Empty:
                if process.poll() is not None:
                    pending.remove((index, (process, queue)))
                continue

            found = URL_PATTERN.search(line)
            if found:
                for other_index, (other, _) in started_others(started, index):
                    stop(other)
                return process, queue, found.group(0)
            if "failed to request quick Tunnel" in line:
                stop(process)
                pending.remove((index, (process, queue)))

    for process, _ in started:
        stop(process)
    return None


def started_others(started: list, winner_index: int):
    """Every runner but the winner, so the losers can be shut down."""
    return [(i, pair) for i, pair in enumerate(started) if i != winner_index]


def publish(url: str) -> None:
    URL_PATH.parent.mkdir(parents=True, exist_ok=True)
    URL_PATH.write_text(url + "\n", encoding="utf-8")
    logger.info("TUNNEL URL: %s", url)
    logger.info("           webhook -> %s/webhook/job", url)
    logger.info("           written to %s", URL_PATH)


def stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def main() -> None:
    parser = argparse.ArgumentParser(description="Keep a Cloudflare tunnel up in front of the agent")
    parser.add_argument("--port", type=int, default=8000, help="Local port the agent listens on")
    parser.add_argument("--once", action="store_true",
                        help="Print the URL and exit instead of holding the tunnel open")
    parser.add_argument("--max-attempts", type=int, default=0,
                        help="Give up after this many failed registrations (0 = never)")
    parser.add_argument("--parallel", type=int, default=4,
                        help="How many tunnels to ask for at once; the first granted wins")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    attempts = 0
    while True:
        attempts += 1
        won = race_for_tunnel(args.port, max(args.parallel, 1))
        process, queue, url = won if won else (None, None, None)

        if not url:
            logger.warning("Attempt %d: Cloudflare did not hand out a tunnel in time", attempts)
            if args.max_attempts and attempts >= args.max_attempts:
                raise SystemExit(f"Gave up after {attempts} attempts")
            time.sleep(RETRY_DELAY)
            continue

        publish(url)
        attempts = 0
        if args.once:
            stop(process)
            return

        # Hold it open. cloudflared logs as it goes; the lines are drained so its
        # pipe cannot fill up and stall the tunnel.
        while process.poll() is None:
            try:
                queue.get(timeout=1.0)
            except Empty:
                pass

        logger.warning("Tunnel dropped (exit %s); starting a new one in %.0fs",
                       process.returncode, RESTART_DELAY)
        time.sleep(RESTART_DELAY)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Stopped")
