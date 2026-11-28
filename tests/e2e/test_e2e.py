"""End-to-end tests against a deployed environment (nightly, see .github/workflows/e2e.yml).

Required env: E2E_GATEWAY_URL, E2E_TOKEN (a real Entra token for the gateway, app-only test principal).
Optional: E2E_EXPECTED_TOOLS (comma separated) to assert the exact tool list for the test principal.
"""

from __future__ import annotations

import os

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

URL = os.environ.get("E2E_GATEWAY_URL", "").rstrip("/")
TOKEN = os.environ.get("E2E_TOKEN", "")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not (URL and TOKEN), reason="E2E_GATEWAY_URL / E2E_TOKEN not set"),
]


def test_ready_and_metadata() -> None:
    assert httpx.get(f"{URL}/readyz", timeout=20).status_code == 200
    meta = httpx.get(f"{URL}/.well-known/oauth-protected-resource/mcp", timeout=20).json()
    assert meta["resource"] == f"{URL}/mcp"
    assert meta["authorization_servers"][0].startswith("https://login.microsoftonline.com/")


def test_unauthenticated_is_401() -> None:
    r = httpx.post(f"{URL}/mcp", json={}, timeout=20)
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Bearer resource_metadata=")


async def test_list_and_call_with_real_token() -> None:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"}, timeout=60)
    async with Client(streamable_http_client(f"{URL}/mcp", http_client=http)) as client:
        names = sorted(t.name for t in (await client.list_tools()).tools)
        expected = os.environ.get("E2E_EXPECTED_TOOLS")
        if expected:
            assert names == sorted(n.strip() for n in expected.split(",") if n.strip())
        if "open_meteo__forecast" in names:
            r = await client.call_tool(
                "open_meteo__forecast", {"latitude": 60.17, "longitude": 24.94, "forecast_days": 1}
            )
            assert not r.is_error
        r = await client.call_tool("petstore__delete_pet", {"petId": 1})
        assert r.is_error  # nobody may delete (explicit deny), and the error must not reveal why
