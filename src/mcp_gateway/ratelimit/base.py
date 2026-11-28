"""Rate limiter protocol (token bucket)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from mcp_gateway.config.models import Rate


@dataclass(frozen=True)
class Bucket:
    key: str
    rate: Rate

    @property
    def capacity(self) -> float:
        return float(self.rate.requests)

    @property
    def refill_per_second(self) -> float:
        return self.rate.requests / self.rate.per_seconds


@dataclass(frozen=True)
class RateResult:
    allowed: bool
    retry_after_seconds: float = 0.0
    exhausted_key: str | None = None


class RateLimiter(ABC):
    """Checks all buckets atomically: one token is taken from each only if every bucket has one."""

    @abstractmethod
    async def acquire(self, buckets: list[Bucket]) -> RateResult: ...

    async def close(self) -> None:  # noqa: B027 - optional hook
        pass
