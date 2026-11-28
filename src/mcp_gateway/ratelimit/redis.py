"""Redis token buckets: one atomic Lua script across all buckets, exact across replicas."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

from mcp_gateway.ratelimit.base import Bucket, RateLimiter, RateResult

log = logging.getLogger(__name__)

# KEYS = bucket keys; ARGV = now, then (capacity, refill_per_second) pairs.
# Returns {1, 0, 0} if allowed, or {0, retry_after_ms, index_of_exhausted_bucket}.
LUA = """
local now = tonumber(ARGV[1])
local levels = {}
local worst_wait, worst_idx = -1, 0
for i, key in ipairs(KEYS) do
  local cap = tonumber(ARGV[2 * i])
  local rate = tonumber(ARGV[2 * i + 1])
  local state = redis.call('HMGET', key, 't', 'ts')
  local tokens = tonumber(state[1]) or cap
  local ts = tonumber(state[2]) or now
  tokens = math.min(cap, tokens + math.max(0, now - ts) * rate)
  levels[i] = tokens
  if tokens < 1 then
    local wait = (1 - tokens) / rate
    if wait > worst_wait then worst_wait, worst_idx = wait, i end
  end
end
local allowed = worst_idx == 0
for i, key in ipairs(KEYS) do
  local cap = tonumber(ARGV[2 * i])
  local rate = tonumber(ARGV[2 * i + 1])
  local t = levels[i]
  if allowed then t = t - 1 end
  redis.call('HSET', key, 't', t, 'ts', now)
  redis.call('EXPIRE', key, math.ceil(cap / rate) + 60)
end
if allowed then return {1, 0, 0} end
return {0, math.ceil(worst_wait * 1000), worst_idx}
"""


class RedisRateLimiter(RateLimiter):
    def __init__(self, url: str, fail_mode: str = "open", prefix: str = "mcpgw:rl:"):
        import redis.asyncio as aioredis

        self._redis: Any = aioredis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
        self._script: Any = self._redis.register_script(LUA)
        self._fail_open = fail_mode == "open"
        self._prefix = prefix

    async def acquire(self, buckets: list[Bucket]) -> RateResult:
        keys = [self._prefix + b.key for b in buckets]
        args: list[float] = [time.time()]
        for b in buckets:
            args += [b.capacity, b.refill_per_second]
        try:
            allowed, wait_ms, idx = await self._script(keys=keys, args=args)
        except Exception as e:
            log.warning(
                "redis rate limiter unavailable; failing %s",
                "open" if self._fail_open else "closed",
                extra={"data": {"error": type(e).__name__}},
            )
            return RateResult(self._fail_open, 0 if self._fail_open else 5)
        if int(allowed) == 1:
            return RateResult(True)
        return RateResult(False, math.ceil(int(wait_ms) / 1000), buckets[int(idx) - 1].key)

    async def close(self) -> None:
        await self._redis.aclose()
