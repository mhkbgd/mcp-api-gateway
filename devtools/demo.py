"""The spec's demo script (section 15) against a running local gateway.

1. User A (Weather.Reader) sees only open_meteo__forecast and gets Helsinki's forecast.
2. User B (Pets.Reader) sees only Petstore GET tools; calling petstore__add_pet by name is denied.
3. User C (Pets.Admin) can add a pet but still cannot delete one (explicit deny rule).

Prerequisite: `make run` (or `make dev`) in another terminal.
"""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Any

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

URL = os.environ.get("MCP_URL", "http://localhost:8000/mcp")
ISSUER = os.environ.get("MOCK_ISSUER_URL", "http://localhost:8080")


def token(user: str, roles: str) -> str:
    r = httpx.post(f"{ISSUER}/dev/mint", json={"user": user, "roles": roles}, timeout=5)
    r.raise_for_status()
    return str(r.json()["access_token"])


async def as_user(user: str, roles: str) -> tuple[Client, httpx2.AsyncClient]:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token(user, roles)}"}, timeout=60)
    return Client(streamable_http_client(URL, http_client=http)), http


def text(result: Any) -> str:
    return "\n".join(getattr(c, "text", "") for c in getattr(result, "content", []))


async def main() -> int:
    failures = 0

    def check(cond: bool, msg: str) -> None:
        nonlocal failures
        print(("  PASS " if cond else "  FAIL ") + msg)
        failures += 0 if cond else 1

    print("1. alice (Weather.Reader)")
    client, _ = await as_user("alice", "Weather.Reader")
    async with client:
        names = [t.name for t in (await client.list_tools()).tools]
        check(names == ["open_meteo__forecast"], f"sees only the forecast tool: {names}")
        r = await client.call_tool(
            "open_meteo__forecast",
            {
                "latitude": 60.17,
                "longitude": 24.94,
                "daily": ["temperature_2m_max", "temperature_2m_min"],
                "timezone": "Europe/Helsinki",
                "forecast_days": 2,
            },
        )
        check(not r.is_error, "forecast for Helsinki returned data" + ("" if not r.is_error else f": {text(r)[:200]}"))

    print("2. bob (Pets.Reader)")
    client, _ = await as_user("bob", "Pets.Reader")
    async with client:
        names = [t.name for t in (await client.list_tools()).tools]
        check(bool(names) and all(n.startswith("petstore__") for n in names), f"sees petstore tools: {names}")
        check("petstore__add_pet" not in names, "add_pet is not listed")
        r = await client.call_tool("petstore__add_pet", {"body": {"name": "Rex", "photoUrls": []}})
        check(r.is_error and "Unknown tool" in text(r), "calling add_pet by name is denied (audit: decision=deny)")
        r = await client.call_tool("petstore__find_pets_by_status", {"status": "available"})
        check(not r.is_error, "find_pets_by_status works" + ("" if not r.is_error else f": {text(r)[:200]}"))

    print("3. carol (Pets.Admin)")
    client, _ = await as_user("carol", "Pets.Admin")
    async with client:
        r = await client.call_tool("petstore__add_pet", {"body": {"id": 424242, "name": "Rex", "photoUrls": []}})
        check(not r.is_error, "can add a pet" + ("" if not r.is_error else f": {text(r)[:200]}"))
        r = await client.call_tool("petstore__delete_pet", {"petId": 424242})
        check(r.is_error and "Unknown tool" in text(r), "cannot delete (explicit deny rule no-deletes-ever)")

    print("\nAll demo steps passed." if failures == 0 else f"\n{failures} demo step(s) failed.")
    print('Audit records for these calls are the JSON lines with "log_type": "mcp_audit" in the gateway output.')
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
