from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.application.use_cases import (
    CheckSubmissionPlagiarismUseCase,
    CleanupMaintenanceUseCase,
    CreateAssignmentCommand,
    CreateAssignmentUseCase,
    CreateCourseCommand,
    CreateCourseUseCase,
    CreateSubmissionCommand,
    CreateSubmissionUseCase,
    ProcessOutboxUseCase,
    RetryFailedOutboxUseCase,
)
from src.domain.entities import (
    CourseStatus,
    OutboxMessage,
    OutboxStatus,
    SubmissionStatus,
    utc_now,
)
from src.infrastructure import InMemoryStore, InMemoryUnitOfWork
from src.infrastructure.db import Base, SqlAlchemyUnitOfWork


class FakePlagiarismGateway:
    """Заглушка PlagiarismGateway для изолированных тестов"""

    def __init__(self, degraded: bool = False) -> None:
        self.degraded = degraded
        self.calls: list[UUID] = []

    async def check_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        self.calls.append(submission_id)
        if self.degraded:
            return {"status": "DEGRADED", "similarity": None, "degraded": True}
        return {"status": "COMPLETED", "similarity": 0.12, "degraded": False}


class ToggleVerificationGateway:
    """Шлюз проверки, имитирующий сбой с последующим восстановлением"""

    def __init__(self) -> None:
        self.should_fail = True

    async def verify_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        if self.should_fail:
            raise RuntimeError("Temporary coordinator outage")
        return {"status": "PROCESSING", "processed": True}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_check_submission_plagiarism_and_idempotency():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)

    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Plagiarism Background Task Course",
            description="Course description exceeding thirty two characters.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assignment = await CreateAssignmentUseCase(uow).execute(
        CreateAssignmentCommand(
            title="Lab 7 Plagiarism",
            description="Background plagiarism task test",
            course_id=course.id,
            attempts_limit=3,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/lab7",
            idempotency_key=uuid4(),
        )
    )
    submission = await CreateSubmissionUseCase(uow=uow).execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/lab7",
            idempotency_key=uuid4(),
        )
    )

    gateway = FakePlagiarismGateway()
    use_case = CheckSubmissionPlagiarismUseCase(uow=uow, plagiarism_gateway=gateway)
    first = await use_case.execute(submission.id)
    assert first["status"] == "COMPLETED"
    assert len(gateway.calls) == 1

    second = await use_case.execute(submission.id)
    assert second["duplicate"] is True
    assert len(gateway.calls) == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_retry_failed_outbox_recovers_after_outage():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    gateway = ToggleVerificationGateway()

    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Outbox Retry Background Course",
            description="Course description exceeding thirty two characters.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assignment = await CreateAssignmentUseCase(uow).execute(
        CreateAssignmentCommand(
            title="Lab 7 Outbox Retry",
            description="Retry failed outbox task test",
            course_id=course.id,
            attempts_limit=3,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/lab7",
            idempotency_key=uuid4(),
        )
    )
    processor = ProcessOutboxUseCase(uow=uow, verification_gateway=gateway)
    submission = await CreateSubmissionUseCase(
        uow=uow, outbox_processor=processor
    ).execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/lab7-retry",
            idempotency_key=uuid4(),
        )
    )

    outbox_msg = next(iter(store.state.outbox.values()))
    assert outbox_msg.status == OutboxStatus.FAILED

    gateway.should_fail = False
    retried = await RetryFailedOutboxUseCase(
        uow=uow, verification_gateway=gateway
    ).execute()
    assert retried == 1
    assert store.state.outbox[outbox_msg.id].status == OutboxStatus.PROCESSED
    assert store.state.submissions[submission.id].status == SubmissionStatus.PROCESSING


@pytest.mark.integration
@pytest.mark.asyncio
async def test_cleanup_maintenance_removes_old_records_in_sqlalchemy():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    uow = SqlAlchemyUnitOfWork(session_factory)

    old_time = utc_now() - timedelta(days=10)
    fresh_time = utc_now()
    async with uow:
        await uow.outbox.add(
            OutboxMessage(
                event_type="submission.created",
                payload={"submission_id": str(uuid4())},
                status=OutboxStatus.PROCESSED,
                created_at=old_time,
                processed_at=old_time,
            )
        )
        await uow.outbox.add(
            OutboxMessage(
                event_type="submission.created",
                payload={"submission_id": str(uuid4())},
                status=OutboxStatus.PROCESSED,
                created_at=fresh_time,
                processed_at=fresh_time,
            )
        )
        await uow.idempotency.save("webhook:fresh", uuid4())
        await uow.commit()

    cleanup = CleanupMaintenanceUseCase(uow)
    res_day = await cleanup.execute(retention_hours=24)
    assert res_day.deleted_outbox == 1
    assert res_day.deleted_idempotency == 0

    res_all = await cleanup.execute(retention_hours=0)
    assert res_all.deleted_outbox == 1
    assert res_all.deleted_idempotency == 1

    await engine.dispose()
