from __future__ import annotations

from mcp_gateway.config.models import ApiKeyAuth
from mcp_gateway.secrets.base import SecretProvider
from mcp_gateway.upstream_auth.base import OutgoingAuth, UpstreamAuth


class ApiKeyUpstreamAuth(UpstreamAuth):
    def __init__(self, cfg: ApiKeyAuth, secrets: SecretProvider):
        self.cfg = cfg
        self.secrets = secrets

    async def apply(self, out: OutgoingAuth) -> None:
        value = await self.secrets.get(self.cfg.value)
        if self.cfg.in_ == "header":
            out.headers[self.cfg.name] = value
        else:
            out.query = [(k, v) for k, v in out.query if k != self.cfg.name]
            out.query.append((self.cfg.name, value))
            out.sensitive_query.add(self.cfg.name)
