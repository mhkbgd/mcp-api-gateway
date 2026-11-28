"""Shared fixtures: an in-process OIDC issuer (self-signed JWKS), token minting, and the full ASGI app."""

from __future__ import annotations

import asyncio
import io
import json
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from mcp_gateway.main import AppOverrides, create_app
from mcp_gateway.settings import Settings

REPO = Path(__file__).resolve().parents[1]
CONFIG_DIR = REPO / "config"
FIXTURES = Path(__file__).parent / "fixtures"
ISSUER = "https://issuer.test"
GATEWAY_URL = "https://gw.test"
AUDIENCE = "mcp-gateway"
PETSTORE_KEY = "pk-test-SUPERSECRET-123"
SESSION_KEY = "session-signing-key-for-tests"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--update-golden", action="store_true", help="rewrite tests/golden/*.json")


@dataclass
class FakeIssuer:
    issuer: str = ISSUER
    key: rsa.RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    kid: str = "test-key-1"
    nonces: dict[str, str] = field(default_factory=dict)  # code -> nonce for the web login flow
    login_user: str = "bob"  # who signs in on the landing page
    login_roles: list[str] = field(default_factory=lambda: ["Pets.Reader"])
    jwks_uri: str = f"{ISSUER}/jwks"

    def jwk(self) -> dict[str, Any]:
        pub = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {**pub, "kid": self.kid, "use": "sig", "alg": "RS256"}

    def mint(
        self,
        *,
        user: str = "alice",
        roles: list[str] | None = None,
        groups: list[str] | None = None,
        aud: str | list[str] = AUDIENCE,
        iss: str | None = None,
        scope: str | None = "mcp.access",
        exp_in: int = 3600,
        alg: str = "RS256",
        extra: dict[str, Any] | None = None,
        kid: str | None = None,
    ) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": iss or self.issuer,
            "aud": aud,
            "sub": user,
            "oid": str(uuid.uuid5(uuid.NAMESPACE_URL, user)),
            "tid": "test-tenant",
            "name": user.capitalize(),
            "preferred_username": f"{user}@example.com",
            "roles": roles or [],
            "groups": groups or [],
            "iat": now,
            "nbf": now,
            "exp": now + exp_in,
            "azp": "test-client",
        }
        if scope is not None:
            claims["scope"] = scope
        claims.update(extra or {})
        if alg == "none":
            return jwt.encode(claims, None, algorithm="none")
        if alg.startswith("HS"):
            return jwt.encode(claims, "x" * 32, algorithm=alg, headers={"kid": kid or self.kid})
        return jwt.encode(claims, self.key, algorithm=alg, headers={"kid": kid or self.kid})

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": self.issuer,
                    "jwks_uri": self.jwks_uri,
                    "authorization_endpoint": f"{self.issuer}/authorize",
                    "token_endpoint": f"{self.issuer}/token",
                },
            )
        if path in ("/jwks", "/test-tenant/discovery/v2.0/keys"):
            return httpx.Response(200, json={"keys": [self.jwk()]})
        if path == "/token":
            form = dict(httpx.QueryParams(request.content.decode()))
            nonce = self.nonces.get(form.get("code", ""))
            if nonce is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            now = int(time.time())
            id_token = jwt.encode(
                {
                    "iss": self.issuer,
                    "aud": form["client_id"],
                    "sub": self.login_user,
                    "oid": str(uuid.uuid5(uuid.NAMESPACE_URL, self.login_user)),
                    "tid": "test-tenant",
                    "name": self.login_user.capitalize(),
                    "preferred_username": f"{self.login_user}@example.com",
                    "roles": self.login_roles,
                    "nonce": nonce,
                    "iat": now,
                    "exp": now + 600,
                },
                self.key,
                algorithm="RS256",
                headers={"kid": self.kid},
            )
            return httpx.Response(200, json={"id_token": id_token, "access_token": "unused", "token_type": "Bearer"})
        return httpx.Response(404)


@pytest.fixture
def issuer() -> FakeIssuer:
    return FakeIssuer()


class Upstream:
    """Programmable fake upstream for the executor (httpx.MockTransport)."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.routes: dict[tuple[str, str], Callable[[httpx.Request], Any]] = {}

    def on(self, method: str, url: str, fn: Callable[[httpx.Request], Any]) -> None:
        self.routes[(method.upper(), url)] = fn

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method, str(request.url.copy_with(query=None)))
        fn = self.routes.get(key)
        if fn is None:
            return httpx.Response(404, json={"message": f"no fake route for {key}"})
        result = fn(request)
        if asyncio.iscoroutine(result):
            result = await result
        if isinstance(result, httpx.Response):
            return result
        return httpx.Response(200, json=result)


@pytest.fixture
def upstream() -> Upstream:
    return Upstream()


async def public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.fixture
def gateway_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for k, v in {
        "OIDC_ISSUER": ISSUER,
        "PUBLIC_BASE_URL": GATEWAY_URL,
        "SECRET_PETSTORE_API_KEY": PETSTORE_KEY,
        "SECRET_SESSION_SIGNING_KEY": SESSION_KEY,
        "SECRET_LANDING_CLIENT_SECRET": "landing-secret-xyz",
        "RATE_LIMIT_BACKEND": "memory",
    }.items():
        monkeypatch.setenv(k, v)
    for k in ("OIDC_DISCOVERY_URL", "PETSTORE_BASE_URL", "OPEN_METEO_BASE_URL", "PETSTORE_TLS_VERIFY"):
        monkeypatch.delenv(k, raising=False)
    yield


@dataclass
class GatewayHarness:
    app: FastAPI
    issuer: FakeIssuer
    upstream: Upstream
    audit: io.StringIO

    @property
    def state(self) -> Any:
        return self.app.state.gw

    def audit_records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.audit.getvalue().splitlines() if line.strip()]

    def http(self, **headers: str) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), base_url=GATEWAY_URL, headers=headers, timeout=30
        )

    @asynccontextmanager
    async def mcp(self, token: str) -> AsyncIterator[Client]:
        http = self.http(Authorization=f"Bearer {token}")
        async with Client(streamable_http_client(f"{GATEWAY_URL}/mcp", http_client=http)) as client:
            yield client


@pytest.fixture
async def gateway(gateway_env: None, issuer: FakeIssuer, upstream: Upstream) -> AsyncIterator[GatewayHarness]:
    audit = io.StringIO()
    app = create_app(
        Settings(env="local", config_dir=CONFIG_DIR, log_level="INFO"),
        AppOverrides(
            oidc_transport=httpx.MockTransport(issuer.handler),
            upstream_transport=httpx.MockTransport(upstream.handle),
            resolver=public_resolver,
            audit_stream=audit,
            configure_logging=False,
        ),
    )
    # The lifespan owns an anyio task group, which must be entered and exited in the same task;
    # pytest-asyncio may run fixture setup and teardown in different tasks, so host it in its own task.
    started, stop = asyncio.Event(), asyncio.Event()

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            started.set()
            await stop.wait()

    task = asyncio.create_task(run_lifespan())
    await asyncio.wait_for(started.wait(), 10)
    for _ in range(200):
        if app.state.gw.verifier.ready:
            break
        await asyncio.sleep(0.01)
    assert app.state.gw.verifier.ready
    try:
        yield GatewayHarness(app=app, issuer=issuer, upstream=upstream, audit=audit)
    finally:
        stop.set()
        await task
