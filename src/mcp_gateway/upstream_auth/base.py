"""UpstreamAuth protocol: adds gateway-held service credentials to an outgoing request.

All types except a future `entra_obo` are *service* credentials: the gateway acts as a trusted client and
per-user authorization happens in the gateway's policy engine, never at the upstream. The caller's own
access token is never forwarded (MCP spec: no token passthrough).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class OutgoingAuth:
    headers: dict[str, str] = field(default_factory=dict)
    query: list[tuple[str, str]] = field(default_factory=list)
    # query parameter names that must never be logged
    sensitive_query: set[str] = field(default_factory=set)


class UpstreamAuth(ABC):
    @abstractmethod
    async def apply(self, out: OutgoingAuth) -> None: ...

    async def close(self) -> None:  # noqa: B027 - optional hook
        pass
