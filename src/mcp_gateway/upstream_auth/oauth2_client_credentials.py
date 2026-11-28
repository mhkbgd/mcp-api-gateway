"""OAuth 2.0 client credentials: token cached until 60s before expiry, single-flight refresh."""

from __future__ import annotations

import asyncio
import time

import httpx

from mcp_gateway.audit.logger import register_secret_value
from mcp_gateway.config.models import OAuth2ClientCredentialsAuth
from mcp_gateway.secrets.base import SecretProvider
from mcp_gateway.upstream_auth.base import OutgoingAuth, UpstreamAuth

REFRESH_MARGIN_SECONDS = 60


class UpstreamAuthError(Exception):
    pass


class OAuth2ClientCredentialsAuthImpl(UpstreamAuth):
    def __init__(
        self,
        cfg: OAuth2ClientCredentialsAuth,
        secrets: SecretProvider,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.cfg = cfg
        self.secrets = secrets
        self._client = httpx.AsyncClient(timeout=15, transport=transport)
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def _token_value(self) -> str:
        if self._token and time.monotonic() < self._expires_at - REFRESH_MARGIN_SECONDS:
            return self._token
        async with self._lock:  # single flight: concurrent callers wait for one refresh
            if self._token and time.monotonic() < self._expires_at - REFRESH_MARGIN_SECONDS:
                return self._token
            data = {
                "grant_type": "client_credentials",
                "client_id": self.cfg.client_id,
                "client_secret": await self.secrets.get(self.cfg.client_secret),
            }
            if self.cfg.scopes:
                data["scope"] = " ".join(self.cfg.scopes)
            if self.cfg.audience:
                data["audience"] = self.cfg.audience
            resp = await self._client.post(self.cfg.token_url, data=data)
            if resp.status_code != 200:
                raise UpstreamAuthError(f"token endpoint returned HTTP {resp.status_code}")
            body = resp.json()
            token = body.get("access_token")
            if not isinstance(token, str):
                raise UpstreamAuthError("token endpoint response has no access_token")
            register_secret_value(token)
            self._token = token
            self._expires_at = time.monotonic() + float(body.get("expires_in", 300))
            return token

    async def apply(self, out: OutgoingAuth) -> None:
        out.headers["Authorization"] = f"Bearer {await self._token_value()}"

    async def close(self) -> None:
        await self._client.aclose()
