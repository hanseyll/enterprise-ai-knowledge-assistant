"""Cache and rate-limiter adapters: Redis (shared across replicas) and in-memory (single
process: local dev and tests)."""

from __future__ import annotations

import time

from redis.asyncio import Redis

from app.domain.ports import RateLimitDecision


class RedisCache:
    def __init__(self, client: Redis) -> None:
        self._r = client

    async def get(self, key: str) -> bytes | None:
        value = await self._r.get(key)
        if value is None:
            return None
        return value if isinstance(value, bytes) else str(value).encode()

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        await self._r.set(key, value, ex=ttl_seconds)


class MemoryCache:
    def __init__(self, max_items: int = 10_000) -> None:
        self._data: dict[str, tuple[float, bytes]] = {}
        self._max = max_items

    async def get(self, key: str) -> bytes | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires < time.monotonic():
            self._data.pop(key, None)
            return None
        return value

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        if len(self._data) >= self._max:
            self._data.pop(next(iter(self._data)))  # FIFO eviction; good enough for dev
        self._data[key] = (time.monotonic() + ttl_seconds, value)


# Fixed-window counter executed atomically in Redis (INCR + EXPIRE in one round trip).
_FIXED_WINDOW = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {current, redis.call('TTL', KEYS[1])}
"""


class RedisRateLimiter:
    """Fixed-window limiter. Simple and O(1); allows up to 2x burst at window edges, which is
    acceptable for cost protection (a sliding-window log would remove that at higher cost)."""

    def __init__(self, client: Redis) -> None:
        self._r = client
        self._script = client.register_script(_FIXED_WINDOW)

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        window = int(time.time() // window_seconds)
        count, ttl = await self._script(keys=[f"rl:{key}:{window}"], args=[window_seconds])
        count, ttl = int(count), max(int(ttl), 1)
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(limit - count, 0),
            retry_after_seconds=ttl if count > limit else 0,
        )


class MemoryRateLimiter:
    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        now = time.time()
        window = int(now // window_seconds)
        bucket = f"{key}:{window}"
        if len(self._counts) > 50_000:
            self._counts.clear()
        self._counts[bucket] = self._counts.get(bucket, 0) + 1
        count = self._counts[bucket]
        retry = int((window + 1) * window_seconds - now) + 1
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(limit - count, 0),
            retry_after_seconds=retry if count > limit else 0,
        )
