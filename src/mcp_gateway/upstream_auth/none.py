from __future__ import annotations

from mcp_gateway.upstream_auth.base import OutgoingAuth, UpstreamAuth


class NoAuth(UpstreamAuth):
    async def apply(self, out: OutgoingAuth) -> None:
        return None
