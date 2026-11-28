"""SecretProvider protocol and helpers."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

from mcp_gateway.audit.logger import register_secret_value
from mcp_gateway.config.models import SECRET_PREFIX, secret_name


class SecretError(Exception):
    pass


class SecretProvider(ABC):
    """Resolves `secret://<name>` references. Values are cached for `ttl` seconds so rotations
    apply without a redeploy. Every resolved value is registered with the log scrubber."""

    def __init__(self, ttl_seconds: float = 300):
        self.ttl = ttl_seconds
        self._cache: dict[str, tuple[float, str]] = {}

    @abstractmethod
    async def _fetch(self, name: str) -> str: ...

    async def get(self, ref_or_name: str) -> str:
        name = secret_name(ref_or_name) if ref_or_name.startswith(SECRET_PREFIX) else ref_or_name
        now = time.monotonic()
        hit = self._cache.get(name)
        if hit and hit[0] > now:
            return hit[1]
        value = await self._fetch(name)
        register_secret_value(value)
        self._cache[name] = (now + self.ttl, value)
        return value

    async def close(self) -> None:  # noqa: B027 - optional hook
        pass
