from __future__ import annotations

import base64

from mcp_gateway.config.models import BasicAuth
from mcp_gateway.secrets.base import SecretProvider
from mcp_gateway.upstream_auth.base import OutgoingAuth, UpstreamAuth


class BasicUpstreamAuth(UpstreamAuth):
    def __init__(self, cfg: BasicAuth, secrets: SecretProvider):
        self.cfg = cfg
        self.secrets = secrets

    async def apply(self, out: OutgoingAuth) -> None:
        password = await self.secrets.get(self.cfg.password)
        raw = f"{self.cfg.username}:{password}".encode()
        out.headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
