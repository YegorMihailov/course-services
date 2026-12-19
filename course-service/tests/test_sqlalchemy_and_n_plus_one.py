from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import event, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.application.use_cases import (
    CreateAssignmentCommand,
    CreateAssignmentUseCase,
    CreateCourseCommand,
    CreateCourseUseCase,
    UpdateCourseCommand,
    UpdateCourseUseCase,
)
from src.domain.entities import CourseStatus
from src.domain.exceptions import ConflictError
from src.infrastructure.db import (
    Base,
    CourseModel,
    SqlAlchemyCourseRepository,
    SqlAlchemyUnitOfWork,
)

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_sqlalchemy_uow_rollback_on_error():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)

    await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Committed Course Title",
            description="Committed course description with enough chars.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )

    # Проверяем откат транзакции через контекстный менеджер UoW
    async with uow:
        courses, total = await uow.courses.list()
    assert total == 1

    with pytest.raises(RuntimeError, match="Rollback inner"):
        async with uow:
            course = courses[0]
            course.apply_updates(title="Should Be Rolled Back")
            await uow.courses.update(course)
            raise RuntimeError("Rollback inner")

    async with uow:
        loaded = await uow.courses.get(courses[0].id)
        assert loaded is not None
        assert loaded.title == "Committed Course Title"

    await engine.dispose()


@pytest.mark.asyncio
async def test_stale_data_error_converted_to_conflict_error():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)

    created = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Optimistic Lock Course",
            description="Testing StaleDataError to ConflictError conversion.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )

    # Эмулируем две параллельные сессии, прочитавшие версию 1
    async with session_factory() as s1, session_factory() as s2:
        m1 = await s1.get(CourseModel, created.id)
        m2 = await s2.get(CourseModel, created.id)
        assert m1 is not None and m2 is not None

        m1.title = "Updated In Session 1"
        await s1.commit()

        # Вторая сессия пытается обновить устаревшую версию -> StaleDataError
        m2.title = "Updated In Session 2"
        uow2 = SqlAlchemyUnitOfWork(session_factory)
        uow2._session = s2
        with pytest.raises(ConflictError):
            await uow2.commit()

    # И проверка через UseCase со старой версией сущности
    async with uow:
        stale_entity = created
        stale_entity.apply_updates(title="Stale Update Attempt")
        with pytest.raises(ConflictError):
            await uow.courses.update(stale_entity)

    await engine.dispose()


def test_http_409_on_conflict_error(app, app_client, admin_headers):
    res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid4())},
        json={
            "title": "Course For 409 Conflict Test",
            "description": "Course description exceeding thirty two characters.",
            "teacher_id": str(uuid4()),
            "status": "ACTIVE",
        },
    )
    assert res.status_code == 201
    course_id = res.json()["id"]

    # Проверяем маппинг ConflictError -> HTTP 409
    from src.web.dependencies import get_uow

    class ConflictingUpdateUseCase(UpdateCourseUseCase):
        async def execute(self, cmd: UpdateCourseCommand):
            raise ConflictError("Version conflict detected")

    original_uow = app.dependency_overrides.copy()
    try:
        from src.web.routers.courses import courses_router

        assert courses_router is not None
        # Подменяем get_uow так, чтобы update выбросил ConflictError
        session_factory = app.dependency_overrides[
            next(iter(app.dependency_overrides))
        ]()

        class ConflictUow(SqlAlchemyUnitOfWork):
            async def __aenter__(self):
                await super().__aenter__()

                async def raise_conflict(_course):
                    raise ConflictError("Version conflict detected")

                self.courses.update = raise_conflict  # type: ignore[method-assign]
                return self

        app.dependency_overrides[get_uow] = lambda: ConflictUow(session_factory)
        conflict_res = app_client.patch(
            f"/api/v1/courses/{course_id}",
            headers=admin_headers,
            json={"title": "Trigger Conflict Response"},
        )
        assert conflict_res.status_code == 409
        assert conflict_res.headers.get("content-type") == "application/problem+json"
        assert conflict_res.json()["status"] == 409
    finally:
        app.dependency_overrides = original_uow


@pytest.mark.asyncio
async def test_detect_and_eliminate_n_plus_one_with_inspect_and_event():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)

    # Наполняем БД 3 курсами, у каждого по 2 задания
    for idx in range(3):
        course = await CreateCourseUseCase(uow).execute(
            CreateCourseCommand(
                title=f"N+1 Course Title #{idx}",
                description="Course description with more than thirty two chars.",
                teacher_id=uuid4(),
                status=CourseStatus.ACTIVE,
                idempotency_key=uuid4(),
            )
        )
        for a_idx in range(2):
            await CreateAssignmentUseCase(uow).execute(
                CreateAssignmentCommand(
                    title=f"Assignment {idx}-{a_idx}",
                    description="Test assignment",
                    course_id=course.id,
                    attempts_limit=5,
                    date_start=date(2026, 9, 1),
                    date_end=date(2026, 10, 1),
                    materials_url="https://example.com/materials",
                    idempotency_key=uuid4(),
                )
            )

    executed_queries: list[str] = []

    def _count_queries(conn, cursor, statement, parameters, context, executemany):
        executed_queries.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _count_queries)
    try:
        # 1. Демонстрация N+1: 1 SELECT курсов + N SELECT заданий через awaitable_attrs
        executed_queries.clear()
        async with session_factory() as session:
            courses = (await session.scalars(select(CourseModel))).all()
            assert len(courses) == 3
            assert "assignments" in inspect(courses[0]).unloaded
            for c in courses:
                items = await c.awaitable_attrs.assignments
                assert len(items) == 2

        n_plus_one_count = len(executed_queries)
        assert n_plus_one_count == 4  # 1 + 3 запросов (N+1)

        # 2. Устранение N+1 через selectinload в SqlAlchemyCourseRepository
        executed_queries.clear()
        async with session_factory() as session:
            repo = SqlAlchemyCourseRepository(session)
            loaded = await repo.list_with_assignments()
            assert len(loaded) == 3
            for _, assignments in loaded:
                assert len(assignments) == 2

        optimized_count = len(executed_queries)
        assert optimized_count == 2  # Всегда 2 запроса вместо 1 + N
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _count_queries)

    await engine.dispose()
