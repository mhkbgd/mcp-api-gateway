"""Minimal MCP client for the local gateway: mint a token, list tools, optionally call one.

    uv run python devtools/mcp_client.py --user bob --roles Pets.Reader
    uv run python devtools/mcp_client.py --user alice --roles Weather.Reader \
        --tool open_meteo__forecast --args '{"latitude": 60.17, "longitude": 24.94, "daily": ["temperature_2m_max"]}'
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


def mint(issuer: str, user: str, roles: str) -> str:
    r = httpx.post(f"{issuer}/dev/mint", json={"user": user, "roles": roles}, timeout=5)
    r.raise_for_status()
    return str(r.json()["access_token"])


async def run(url: str, token: str, tool: str | None, args: dict[str, object]) -> int:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60)
    async with Client(streamable_http_client(url, http_client=http)) as client:
        listed = await client.list_tools()
        print(f"{len(listed.tools)} tool(s) visible:")
        for t in listed.tools:
            print(f"  - {t.name}: {(t.title or t.description or '').splitlines()[0][:70]}")
        if tool:
            result = await client.call_tool(tool, args)
            print(f"\ncall {tool} -> isError={getattr(result, 'is_error', None)}")
            for c in getattr(result, "content", []):
                print(getattr(c, "text", c))
            return 1 if getattr(result, "is_error", False) else 0
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.environ.get("MCP_URL", "http://localhost:8000/mcp"))
    ap.add_argument("--issuer", default=os.environ.get("MOCK_ISSUER_URL", "http://localhost:8080"))
    ap.add_argument("--user", default="alice")
    ap.add_argument("--roles", default="Weather.Reader")
    ap.add_argument("--token", default=None, help="use this bearer token instead of minting one")
    ap.add_argument("--tool")
    ap.add_argument("--args", default="{}")
    a = ap.parse_args()
    token = a.token or mint(a.issuer, a.user, a.roles)
    return asyncio.run(run(a.url, token, a.tool, json.loads(a.args)))


if __name__ == "__main__":
    sys.exit(main())
