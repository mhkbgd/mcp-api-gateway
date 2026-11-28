from __future__ import annotations

from mcp_gateway.config.models import BearerAuth
from mcp_gateway.secrets.base import SecretProvider
from mcp_gateway.upstream_auth.base import OutgoingAuth, UpstreamAuth


class BearerUpstreamAuth(UpstreamAuth):
    def __init__(self, cfg: BearerAuth, secrets: SecretProvider):
        self.cfg = cfg
        self.secrets = secrets

    async def apply(self, out: OutgoingAuth) -> None:
        out.headers["Authorization"] = f"Bearer {await self.secrets.get(self.cfg.token)}"
