import asyncio
from datetime import date
from uuid import uuid4

from src.application.use_cases import (
    CreateAssignmentCommand,
    CreateAssignmentUseCase,
    CreateCourseCommand,
    CreateCourseUseCase,
    CreateReviewCommand,
    CreateSubmissionCommand,
    CreateSubmissionReviewUseCase,
    CreateSubmissionUseCase,
    ProcessOutboxUseCase,
)
from src.core.config import get_settings
from src.domain.entities import CourseStatus, ReviewStatus, ReviewType
from src.infrastructure import (
    ExternalVerificationAdapter,
    SqlAlchemyUnitOfWork,
    build_engine,
    build_session_factory,
)
from src.infrastructure.db import SqlAlchemyCourseRepository


async def seed_and_verify() -> None:
    """Наполняет базу данных тестовыми сущностями и проверяет выборку"""
    settings = get_settings()
    engine = build_engine(settings)
    session_factory = build_session_factory(engine)
    uow = SqlAlchemyUnitOfWork(session_factory)

    teacher_id = uuid4()
    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Async Python and SQLAlchemy",
            description="Laboratory work covering async repositories, UoW and Alembic.",
            teacher_id=teacher_id,
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assignment = await CreateAssignmentUseCase(uow).execute(
        CreateAssignmentCommand(
            title="Lab 5 ORM and Migrations",
            description="Implement async repositories, UoW and Alembic migrations.",
            course_id=course.id,
            attempts_limit=5,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 15),
            materials_url="https://example.com/materials/lab5",
            idempotency_key=uuid4(),
        )
    )
    outbox_processor = ProcessOutboxUseCase(
        uow=uow, verification_gateway=ExternalVerificationAdapter()
    )
    submission = await CreateSubmissionUseCase(
        uow=uow, outbox_processor=outbox_processor
    ).execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/course-services-lab5",
            idempotency_key=uuid4(),
        )
    )
    review = await CreateSubmissionReviewUseCase(uow).execute(
        CreateReviewCommand(
            submission_id=submission.id,
            type=ReviewType.MANUAL,
            feedback="ORM models, UoW and migrations verified.",
            rank=10.0,
            status=ReviewStatus.PASSED,
        )
    )

    async with session_factory() as session:
        repo = SqlAlchemyCourseRepository(session)
        loaded = await repo.list_with_assignments()
        print(
            f"Seeded course={course.id}, assignment={assignment.id}, "
            f"submission={submission.id}, review={review.id}"
        )
        print(f"Loaded courses with assignments count: {len(loaded)}")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed_and_verify())
