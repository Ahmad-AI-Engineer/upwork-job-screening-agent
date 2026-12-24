"""Sign in to Hive Mind and list its tools. Saves nothing to Hive Mind.

The first run opens a browser for the Zoho sign-in; later runs reuse the saved token.

    .venv\\Scripts\\python scripts\\hivemind_check.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# A person is running this and is waiting to sign in, so here the browser may open.
os.environ["HIVEMIND_ALLOW_BROWSER"] = "1"

from app.hivemind import hivemind_session  # noqa: E402


async def main() -> None:
    async with hivemind_session() as session:
        print("Connected to Hive Mind.")
        tools = await session.list_tools()
        print(f"\n{len(tools.tools)} tool(s):")
        for tool in tools.tools:
            print(f"\n=== {tool.name}")
            print(tool.description or "(no description)")
            print("input schema:", json.dumps(tool.input_schema, indent=2))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    asyncio.run(main())
