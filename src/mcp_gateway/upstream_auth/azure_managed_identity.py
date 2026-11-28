"""Token for Azure-hosted upstreams via managed identity (DefaultAzureCredential)."""

from __future__ import annotations

from typing import Any

from mcp_gateway.audit.logger import register_secret_value
from mcp_gateway.config.models import AzureManagedIdentityAuth
from mcp_gateway.upstream_auth.base import OutgoingAuth, UpstreamAuth


class AzureManagedIdentityUpstreamAuth(UpstreamAuth):
    def __init__(self, cfg: AzureManagedIdentityAuth):
        from azure.identity.aio import DefaultAzureCredential, ManagedIdentityCredential

        self.cfg = cfg
        self._credential: Any = (
            ManagedIdentityCredential(client_id=cfg.client_id) if cfg.client_id else DefaultAzureCredential()
        )

    async def apply(self, out: OutgoingAuth) -> None:
        token = await self._credential.get_token(self.cfg.scope)  # azure-identity caches and refreshes
        register_secret_value(token.token)
        out.headers["Authorization"] = f"Bearer {token.token}"

    async def close(self) -> None:
        await self._credential.close()
