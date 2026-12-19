import logging
import time
from typing import Optional

from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.application.interfaces import CacheBackend

logger = logging.getLogger(__name__)


class RedisCacheAdapter(CacheBackend):
    """Адаптер кэша на базе Redis с безопасной деградацией при сбое"""

    def __init__(self, redis_client: Redis) -> None:
        self._redis = redis_client

    async def get(self, key: str) -> Optional[str]:
        try:
            value = await self._redis.get(key)
            if value is None:
                return None
            return value.decode("utf-8") if isinstance(value, bytes) else str(value)
        except (RedisError, OSError) as exc:
            logger.warning("Redis cache GET failed for key %s: %s", key, exc)
            return None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            await self._redis.set(key, value, ex=max(1, ttl_seconds))
        except (RedisError, OSError) as exc:
            logger.warning("Redis cache SET failed for key %s: %s", key, exc)

    async def delete(self, *keys: str) -> None:
        if not keys:
            return
        try:
            await self._redis.delete(*keys)
        except (RedisError, OSError) as exc:
            logger.warning("Redis cache DELETE failed for keys %s: %s", keys, exc)

    async def incr(self, key: str) -> int:
        try:
            return int(await self._redis.incr(key))
        except (RedisError, OSError) as exc:
            logger.warning("Redis cache INCR failed for key %s: %s", key, exc)
            return 0


class InMemoryCacheAdapter(CacheBackend):
    """In-memory реализация кэша для изолированных тестов"""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}

    async def get(self, key: str) -> Optional[str]:
        entry = self._data.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if time.monotonic() >= expires_at:
            self._data.pop(key, None)
            return None
        return value

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._data[key] = (value, time.monotonic() + max(1, ttl_seconds))

    async def delete(self, *keys: str) -> None:
        for key in keys:
            self._data.pop(key, None)

    async def incr(self, key: str) -> int:
        current = await self.get(key)
        next_val = (int(current) if current is not None else 0) + 1
        self._data[key] = (str(next_val), time.monotonic() + 86_400)
        return next_val


class NullCacheAdapter(CacheBackend):
    """Заглушка кэша при выключенном кэшировании"""

    async def get(self, key: str) -> Optional[str]:
        return None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        return None

    async def delete(self, *keys: str) -> None:
        return None

    async def incr(self, key: str) -> int:
        return 0
