import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


class RedisRateLimiter:
    """Ограничитель частоты запросов на базе Redis с фиксированным окном"""

    def __init__(self, redis_client: Redis) -> None:
        self._redis = redis_client

    async def check_rate_limit(
        self, key: str, limit: int, window_seconds: int
    ) -> tuple[bool, int]:
        window = max(1, window_seconds)
        bucket = int(time.time()) // window
        redis_key = f"ratelimit:{key}:{bucket}"
        try:
            count = int(await self._redis.incr(redis_key))
            if count == 1:
                await self._redis.expire(redis_key, window)
            if count > limit:
                ttl = int(await self._redis.ttl(redis_key))
                retry_after = ttl if ttl > 0 else window
                return False, retry_after
            return True, 0
        except (RedisError, OSError) as exc:
            logger.warning("Redis rate limiter failed for key %s: %s", key, exc)
            return True, 0


class InMemoryRateLimiter:
    """In-memory ограничитель частоты запросов для тестов без Redis"""

    def __init__(self) -> None:
        self._buckets: dict[str, tuple[int, float]] = {}

    async def check_rate_limit(
        self, key: str, limit: int, window_seconds: int
    ) -> tuple[bool, int]:
        window = max(1, window_seconds)
        now = time.monotonic()
        bucket = int(time.time()) // window
        bucket_key = f"ratelimit:{key}:{bucket}"
        count, expires_at = self._buckets.get(bucket_key, (0, now + window))
        if now >= expires_at:
            count = 0
            expires_at = now + window
        count += 1
        self._buckets[bucket_key] = (count, expires_at)
        if count > limit:
            retry_after = max(1, int(expires_at - now))
            return False, retry_after
        return True, 0
