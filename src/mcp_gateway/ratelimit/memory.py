"""In-memory token buckets (per replica: effective limit = limit x replicas)."""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Callable

from mcp_gateway.ratelimit.base import Bucket, RateLimiter, RateResult


class MemoryRateLimiter(RateLimiter):
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 100_000):
        self._clock = clock
        self._state: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_ts)
        self._lock = asyncio.Lock()
        self._max_keys = max_keys

    def _level(self, b: Bucket, now: float) -> float:
        tokens, last = self._state.get(b.key, (b.capacity, now))
        return min(b.capacity, tokens + (now - last) * b.refill_per_second)

    async def acquire(self, buckets: list[Bucket]) -> RateResult:
        async with self._lock:
            now = self._clock()
            levels = [(b, self._level(b, now)) for b in buckets]
            empty = [(b, lvl) for b, lvl in levels if lvl < 1.0]
            if empty:
                b, lvl = max(empty, key=lambda x: (1.0 - x[1]) / x[0].refill_per_second)
                for bb, ll in levels:
                    self._state[bb.key] = (ll, now)
                return RateResult(False, math.ceil((1.0 - lvl) / b.refill_per_second), b.key)
            for b, lvl in levels:
                self._state[b.key] = (lvl - 1.0, now)
            if len(self._state) > self._max_keys:  # crude bound: drop the oldest-updated half
                for k, _ in sorted(self._state.items(), key=lambda kv: kv[1][1])[: self._max_keys // 2]:
                    del self._state[k]
            return RateResult(True)
