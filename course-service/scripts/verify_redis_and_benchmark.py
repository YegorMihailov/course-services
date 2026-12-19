import asyncio
import time
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.application.use_cases import (
    CreateCourseCommand,
    CreateCourseUseCase,
    GetCourseUseCase,
)
from src.core.config import get_settings
from src.domain.entities import CourseStatus
from src.infrastructure.cache import (
    NullCacheAdapter,
    RedisCacheAdapter,
    RedisRateLimiter,
)
from src.infrastructure.db import Base, SqlAlchemyUnitOfWork
from src.infrastructure.tasks import celery_app


async def main() -> None:
    """Проверяет живой Redis, Rate Limiter, брокер Celery и сравнивает кэширование"""
    settings = get_settings()
    redis_client = Redis.from_url(
        settings.redis.url,
        socket_connect_timeout=settings.redis.socket_timeout,
        socket_timeout=settings.redis.socket_timeout,
    )
    try:
        pong = await redis_client.ping()
        print(f"Redis PING: {pong}")

        cache = RedisCacheAdapter(redis_client)
        test_key = f"verify:{uuid4()}"
        await cache.set(test_key, "hello-redis", ttl_seconds=30)
        assert await cache.get(test_key) == "hello-redis"
        await cache.delete(test_key)
        assert await cache.get(test_key) is None
        print("RedisCacheAdapter: OK")

        limiter = RedisRateLimiter(redis_client)
        rl_key = f"verify-client-{uuid4()}"
        results = [
            await limiter.check_rate_limit(rl_key, limit=3, window_seconds=30)
            for _ in range(4)
        ]
        assert [r[0] for r in results] == [True, True, True, False]
        assert results[3][1] > 0
        print(f"RedisRateLimiter: OK (4th retry_after={results[3][1]}s)")

        with celery_app.connection() as conn:
            conn.ensure_connection(max_retries=1)
        print(f"Celery broker connected: {settings.celery.broker_url}")

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(
            bind=engine, class_=AsyncSession, expire_on_commit=False
        )
        uow = SqlAlchemyUnitOfWork(session_factory)
        course = await CreateCourseUseCase(uow).execute(
            CreateCourseCommand(
                title="Redis Benchmark Course Title",
                description="Comparing uncached vs cached course reads in Lab 7.",
                teacher_id=uuid4(),
                status=CourseStatus.ACTIVE,
                idempotency_key=uuid4(),
            )
        )

        select_count = 0

        def _count(conn, cursor, statement, parameters, context, executemany):
            nonlocal select_count
            if statement.lstrip().upper().startswith("SELECT"):
                select_count += 1

        event.listen(engine.sync_engine, "before_cursor_execute", _count)
        reads = 100
        try:
            null_uc = GetCourseUseCase(uow, cache=NullCacheAdapter())
            select_count = 0
            t0 = time.perf_counter()
            for _ in range(reads):
                await null_uc.execute(course.id)
            uncached_ms = (time.perf_counter() - t0) * 1000
            uncached_sql = select_count

            redis_uc = GetCourseUseCase(uow, cache=cache, cache_ttl_seconds=60)
            select_count = 0
            t1 = time.perf_counter()
            for _ in range(reads):
                await redis_uc.execute(course.id)
            cached_ms = (time.perf_counter() - t1) * 1000
            cached_sql = select_count
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _count)
            await cache.delete(f"course:{course.id}")
            await engine.dispose()

        print(
            f"Benchmark ({reads} reads): "
            f"OFF={uncached_ms:.2f}ms / {uncached_sql} SELECTs | "
            f"ON={cached_ms:.2f}ms / {cached_sql} SELECTs"
        )
    finally:
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
