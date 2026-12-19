from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.application.use_cases import (
    CreateAssignmentCommand,
    CreateAssignmentUseCase,
    CreateCourseCommand,
    CreateCourseUseCase,
    DeleteAssignmentUseCase,
    DeleteCourseUseCase,
    GetAssignmentUseCase,
    GetCourseUseCase,
    ListCoursesQuery,
    ListCoursesUseCase,
    UpdateAssignmentCommand,
    UpdateAssignmentUseCase,
    UpdateCourseCommand,
    UpdateCourseUseCase,
)
from src.core.config import RateLimitSettings, Settings
from src.domain.entities import CourseStatus
from src.domain.exceptions import NotFoundError
from src.infrastructure.cache import (
    InMemoryCacheAdapter,
    InMemoryRateLimiter,
    NullCacheAdapter,
)
from src.infrastructure.db import Base, SqlAlchemyUnitOfWork
from src.web.app import create_app
from src.web.dependencies import get_rate_limiter
from src.web.routers import service_router

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_cache_aside_and_invalidation_for_courses():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)
    cache = InMemoryCacheAdapter()
    queries: list[str] = []

    def _track(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _track)
    try:
        course = await CreateCourseUseCase(uow, cache=cache).execute(
            CreateCourseCommand(
                title="Cache Aside Architecture Course",
                description="Course description with more than thirty two chars.",
                teacher_id=uuid4(),
                status=CourseStatus.ACTIVE,
                idempotency_key=uuid4(),
            )
        )

        queries.clear()
        first = await GetCourseUseCase(uow, cache=cache).execute(course.id)
        assert first.id == course.id
        assert len(queries) == 1

        queries.clear()
        second = await GetCourseUseCase(uow, cache=cache).execute(course.id)
        assert second.title == course.title
        assert len(queries) == 0

        queries.clear()
        list_miss, total_miss = await ListCoursesUseCase(uow, cache=cache).execute(
            ListCoursesQuery(limit=10, offset=0)
        )
        assert total_miss == 1 and len(list_miss) == 1
        assert len(queries) >= 1

        queries.clear()
        list_hit, total_hit = await ListCoursesUseCase(uow, cache=cache).execute(
            ListCoursesQuery(limit=10, offset=0)
        )
        assert total_hit == 1 and len(list_hit) == 1
        assert len(queries) == 0

        await UpdateCourseUseCase(uow, cache=cache).execute(
            UpdateCourseCommand(
                course_id=course.id, title="Updated Cached Course Title"
            )
        )
        queries.clear()
        after_update = await GetCourseUseCase(uow, cache=cache).execute(course.id)
        assert after_update.title == "Updated Cached Course Title"
        assert len(queries) == 1

        queries.clear()
        reloaded_list, _ = await ListCoursesUseCase(uow, cache=cache).execute(
            ListCoursesQuery(limit=10, offset=0)
        )
        assert reloaded_list[0].title == "Updated Cached Course Title"
        assert len(queries) >= 1

        await DeleteCourseUseCase(uow, cache=cache).execute(course.id)
        with pytest.raises(NotFoundError):
            await GetCourseUseCase(uow, cache=cache).execute(course.id)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _track)

    await engine.dispose()


@pytest.mark.asyncio
async def test_cache_aside_for_assignments_and_null_cache_comparison():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)
    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Course For Assignment Cache Test",
            description="Course description exceeding thirty two characters.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assignment = await CreateAssignmentUseCase(uow).execute(
        CreateAssignmentCommand(
            title="Lab 7 Cache",
            description="Compare cached and uncached reads",
            course_id=course.id,
            attempts_limit=4,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/lab7",
            idempotency_key=uuid4(),
        )
    )

    select_count = 0

    def _count(conn, cursor, statement, parameters, context, executemany):
        nonlocal select_count
        if statement.lstrip().upper().startswith("SELECT"):
            select_count += 1

    event.listen(engine.sync_engine, "before_cursor_execute", _count)
    try:
        select_count = 0
        null_cache = NullCacheAdapter()
        for _ in range(5):
            await GetAssignmentUseCase(uow, cache=null_cache).execute(assignment.id)
        uncached_queries = select_count
        assert uncached_queries == 5

        select_count = 0
        cache = InMemoryCacheAdapter()
        for _ in range(5):
            await GetAssignmentUseCase(uow, cache=cache).execute(assignment.id)
        cached_queries = select_count
        assert cached_queries == 1

        await UpdateAssignmentUseCase(uow, cache=cache).execute(
            UpdateAssignmentCommand(
                assignment_id=assignment.id, title="Updated Lab 7 Cache"
            )
        )
        updated = await GetAssignmentUseCase(uow, cache=cache).execute(assignment.id)
        assert updated.title == "Updated Lab 7 Cache"

        await DeleteAssignmentUseCase(uow, cache=cache).execute(assignment.id)
        with pytest.raises(NotFoundError):
            await GetAssignmentUseCase(uow, cache=cache).execute(assignment.id)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _count)

    await engine.dispose()


def test_rate_limit_middleware_returns_429_with_retry_after():
    from fastapi import APIRouter

    test_router = APIRouter()

    @test_router.get("/api/v1/ping-limit")
    async def ping():
        return {"ok": True}

    settings = Settings(
        rate_limit=RateLimitSettings(enabled=True, max_requests=2, window_seconds=60)
    )
    app = create_app(settings, (service_router, test_router))
    limiter = InMemoryRateLimiter()
    app.dependency_overrides[get_rate_limiter] = lambda: limiter

    client = TestClient(app)
    assert client.get("/api/v1/ping-limit").status_code == 200
    assert client.get("/api/v1/ping-limit").status_code == 200

    blocked = client.get("/api/v1/ping-limit")
    assert blocked.status_code == 429
    assert blocked.headers.get("content-type") == "application/problem+json"
    assert "Retry-After" in blocked.headers
    assert "X-Request-ID" in blocked.headers
    assert blocked.json()["code"] == "RateLimitExceeded"
