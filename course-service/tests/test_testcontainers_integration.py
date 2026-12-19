from datetime import date
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from src.application.use_cases import (
    CreateAssignmentCommand,
    CreateAssignmentUseCase,
    CreateCourseCommand,
    CreateCourseUseCase,
    CreateReviewCommand,
    CreateSubmissionCommand,
    CreateSubmissionReviewUseCase,
    CreateSubmissionUseCase,
    DeleteCourseUseCase,
    GetCourseUseCase,
    UpdateCourseCommand,
    UpdateCourseUseCase,
)
from src.domain.entities import (
    CourseStatus,
    ReviewStatus,
    ReviewType,
)
from src.domain.exceptions import ConflictError, NotFoundError
from src.infrastructure.cache import RedisCacheAdapter, RedisRateLimiter
from src.infrastructure.db import (
    Base,
    CourseModel,
    SqlAlchemyCourseRepository,
    SqlAlchemyUnitOfWork,
)

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def postgres_url() -> str:
    with PostgresContainer("postgres:17-alpine", driver="asyncpg") as container:
        yield container.get_connection_url()


@pytest.fixture(scope="module")
def redis_url() -> str:
    with RedisContainer("redis:7-alpine") as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)
        yield f"redis://{host}:{port}/0"


async def _prepare_postgres_engine(db_url: str):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    return engine


@pytest.mark.asyncio
async def test_postgres_testcontainer_crud_rollback_and_conflict(postgres_url: str):
    engine = await _prepare_postgres_engine(postgres_url)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)
    try:
        course_key = uuid4()
        course = await CreateCourseUseCase(uow).execute(
            CreateCourseCommand(
                title="Postgres Testcontainer Course",
                description="Full integration course description over thirty two chars",
                teacher_id=uuid4(),
                status=CourseStatus.ACTIVE,
                idempotency_key=course_key,
            )
        )
        repeated = await CreateCourseUseCase(uow).execute(
            CreateCourseCommand(
                title="Postgres Testcontainer Course",
                description="Full integration course description over thirty two chars",
                teacher_id=course.teacher_id,
                status=CourseStatus.ACTIVE,
                idempotency_key=course_key,
            )
        )
        assert repeated.id == course.id

        assignment = await CreateAssignmentUseCase(uow).execute(
            CreateAssignmentCommand(
                title="Lab 8 Postgres",
                description="Testcontainers PostgreSQL verification",
                course_id=course.id,
                attempts_limit=5,
                date_start=date(2026, 9, 1),
                date_end=date(2026, 10, 1),
                materials_url="https://example.com/lab8",
                idempotency_key=uuid4(),
            )
        )
        submission = await CreateSubmissionUseCase(uow).execute(
            CreateSubmissionCommand(
                assignment_id=assignment.id,
                repository_url="https://github.com/student/lab8",
                idempotency_key=uuid4(),
            )
        )
        review = await CreateSubmissionReviewUseCase(uow).execute(
            CreateReviewCommand(
                submission_id=submission.id,
                type=ReviewType.MANUAL,
                feedback="Verified on real PostgreSQL",
                rank=9.5,
                status=ReviewStatus.PASSED,
            )
        )
        assert review.rank == 9.5

        with pytest.raises(RuntimeError):
            async with uow:
                stale = await uow.courses.get(course.id)
                assert stale is not None
                stale.apply_updates(title="Must Roll Back On Error")
                await uow.courses.update(stale)
                raise RuntimeError("Force rollback")

        async with uow:
            still_original = await uow.courses.get(course.id)
            assert still_original is not None
            assert still_original.title == "Postgres Testcontainer Course"

        async with session_factory() as s1, session_factory() as s2:
            m1 = await s1.get(CourseModel, course.id)
            m2 = await s2.get(CourseModel, course.id)
            assert m1 is not None and m2 is not None
            m1.title = "Updated First"
            await s1.commit()
            m2.title = "Updated Second"
            uow2 = SqlAlchemyUnitOfWork(session_factory)
            uow2._session = s2
            with pytest.raises(ConflictError):
                await uow2.commit()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_testcontainer_eager_load_eliminates_n_plus_one(
    postgres_url: str,
):
    engine = await _prepare_postgres_engine(postgres_url)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)
    try:
        for idx in range(2):
            course = await CreateCourseUseCase(uow).execute(
                CreateCourseCommand(
                    title=f"Postgres Eager Course {idx}",
                    description="Course description with more than thirty two chars",
                    teacher_id=uuid4(),
                    status=CourseStatus.ACTIVE,
                    idempotency_key=uuid4(),
                )
            )
            for a_idx in range(2):
                await CreateAssignmentUseCase(uow).execute(
                    CreateAssignmentCommand(
                        title=f"PG Assignment {idx}-{a_idx}",
                        description="Eager loading test",
                        course_id=course.id,
                        attempts_limit=4,
                        date_start=date(2026, 9, 1),
                        date_end=date(2026, 10, 1),
                        materials_url="https://example.com/pg",
                        idempotency_key=uuid4(),
                    )
                )

        queries: list[str] = []

        def _count(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                queries.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", _count)
        try:
            async with session_factory() as session:
                loaded = await SqlAlchemyCourseRepository(
                    session
                ).list_with_assignments()
                assert len(loaded) == 2
                assert all(len(items) == 2 for _, items in loaded)
            assert len(queries) == 2
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _count)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_redis_testcontainer_cache_aside_and_invalidation(
    postgres_url: str, redis_url: str
):
    engine = await _prepare_postgres_engine(postgres_url)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)
    redis_client = Redis.from_url(redis_url)
    cache = RedisCacheAdapter(redis_client)

    queries: list[str] = []

    def _track(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    try:
        course = await CreateCourseUseCase(uow, cache=cache).execute(
            CreateCourseCommand(
                title="Postgres Plus Redis Course",
                description="Combined PostgreSQL and Redis testcontainer test",
                teacher_id=uuid4(),
                status=CourseStatus.ACTIVE,
                idempotency_key=uuid4(),
            )
        )
        event.listen(engine.sync_engine, "before_cursor_execute", _track)
        try:
            queries.clear()
            miss = await GetCourseUseCase(uow, cache=cache).execute(course.id)
            assert miss.id == course.id
            assert len(queries) == 1

            queries.clear()
            hit = await GetCourseUseCase(uow, cache=cache).execute(course.id)
            assert hit.title == course.title
            assert len(queries) == 0

            await UpdateCourseUseCase(uow, cache=cache).execute(
                UpdateCourseCommand(
                    course_id=course.id, title="Updated Postgres Redis Title"
                )
            )
            queries.clear()
            after_update = await GetCourseUseCase(uow, cache=cache).execute(course.id)
            assert after_update.title == "Updated Postgres Redis Title"
            assert len(queries) == 1

            await DeleteCourseUseCase(uow, cache=cache).execute(course.id)
            with pytest.raises(NotFoundError):
                await GetCourseUseCase(uow, cache=cache).execute(course.id)
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _track)
    finally:
        await redis_client.aclose()
        await engine.dispose()


@pytest.mark.asyncio
async def test_redis_testcontainer_rate_limiter(redis_url: str):
    redis_client = Redis.from_url(redis_url)
    limiter = RedisRateLimiter(redis_client)
    key = f"tc-user-{uuid4()}"
    try:
        outcomes = [
            await limiter.check_rate_limit(key, limit=3, window_seconds=30)
            for _ in range(4)
        ]
        assert [allowed for allowed, _ in outcomes] == [True, True, True, False]
        assert outcomes[3][1] > 0
    finally:
        await redis_client.aclose()
