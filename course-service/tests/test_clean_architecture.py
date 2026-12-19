from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest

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
from src.domain.entities import (
    CourseStatus,
    OutboxStatus,
    ReviewStatus,
    ReviewType,
    SubmissionEntity,
    SubmissionStatus,
)
from src.domain.exceptions import BusinessRuleError
from src.infrastructure import InMemoryStore, InMemoryUnitOfWork

pytestmark = pytest.mark.unit


class FakeVerificationGateway:
    """Изолированная заглушка VerificationGateway для unit-тестов"""

    def __init__(self, status: str = "PROCESSING", should_raise: bool = False) -> None:
        self.status = status
        self.should_raise = should_raise
        self.calls: list[tuple[UUID, str]] = []

    async def verify_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        self.calls.append((submission_id, repository_url))
        if self.should_raise:
            raise RuntimeError("External service unavailable")
        return {"status": self.status, "processed": self.status != "FAILED"}


@pytest.mark.asyncio
async def test_uow_rollback_discards_uncommitted_changes():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    submission = SubmissionEntity(
        assignment_id=uuid4(),
        repository_url="https://github.com/student/repo",
    )

    with pytest.raises(RuntimeError, match="Simulated failure"):
        async with uow:
            await uow.submissions.create(submission)
            raise RuntimeError("Simulated failure")

    assert len(store.state.submissions) == 0


@pytest.mark.asyncio
async def test_assignment_invalid_dates_rejected_by_domain():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)

    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Clean Architecture Course",
            description="Detailed course description exceeding thirty two chars.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )

    with pytest.raises(BusinessRuleError, match="раньше даты начала"):
        await CreateAssignmentUseCase(uow).execute(
            CreateAssignmentCommand(
                title="Invalid Dates Assignment",
                description="Date end is earlier than date start.",
                course_id=course.id,
                attempts_limit=3,
                date_start=date(2026, 10, 10),
                date_end=date(2026, 10, 1),
                materials_url="https://example.com/materials",
                idempotency_key=uuid4(),
            )
        )


@pytest.mark.asyncio
async def test_isolated_submission_with_transactional_outbox():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    gateway = FakeVerificationGateway(status="PROCESSING")

    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Isolated Testing Course",
            description="Detailed description for isolated clean architecture test.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assignment = await CreateAssignmentUseCase(uow).execute(
        CreateAssignmentCommand(
            title="Lab 4",
            description="Implement Clean Architecture and Outbox",
            course_id=course.id,
            attempts_limit=5,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/lab4",
            idempotency_key=uuid4(),
        )
    )

    # 1. Создаём сдачу без немедленной отправки outbox — сообщение остаётся PENDING
    create_submission = CreateSubmissionUseCase(uow=uow, outbox_processor=None)
    submission = await create_submission.execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/lab4",
            idempotency_key=uuid4(),
        )
    )
    assert submission.status == SubmissionStatus.SUBMITTED
    assert len(store.state.outbox) == 1
    outbox_msg = next(iter(store.state.outbox.values()))
    assert outbox_msg.status == OutboxStatus.PENDING
    assert outbox_msg.event_type == "submission.created"

    # 2. Обрабатываем outbox изолированно через FakeVerificationGateway
    processed = await ProcessOutboxUseCase(uow, gateway).execute()
    assert processed == 1
    assert len(gateway.calls) == 1
    assert gateway.calls[0][0] == submission.id
    assert store.state.outbox[outbox_msg.id].status == OutboxStatus.PROCESSED
    assert store.state.submissions[submission.id].status == SubmissionStatus.PROCESSING


@pytest.mark.asyncio
async def test_outbox_handles_gateway_failure_and_duplicate_review_blocked():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    failing_gateway = FakeVerificationGateway(should_raise=True)

    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Outbox Failure Handling Course",
            description="Detailed description for outbox failure handling test.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assignment = await CreateAssignmentUseCase(uow).execute(
        CreateAssignmentCommand(
            title="Lab 4 Failure Test",
            description="Verify outbox failure state",
            course_id=course.id,
            attempts_limit=3,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/lab4",
            idempotency_key=uuid4(),
        )
    )

    outbox_processor = ProcessOutboxUseCase(
        uow=uow, verification_gateway=failing_gateway
    )
    submission = await CreateSubmissionUseCase(
        uow=uow, outbox_processor=outbox_processor
    ).execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/lab4",
            idempotency_key=uuid4(),
        )
    )

    outbox_msg = next(iter(store.state.outbox.values()))
    assert outbox_msg.status == OutboxStatus.FAILED
    assert outbox_msg.error == "External service unavailable"

    # Повторное создание рецензии для одной сдачи запрещено бизнес-правилом
    review_uc = CreateSubmissionReviewUseCase(uow)
    await review_uc.execute(
        CreateReviewCommand(
            submission_id=submission.id,
            type=ReviewType.MANUAL,
            feedback="Good architecture!",
            rank=9.0,
            status=ReviewStatus.PASSED,
        )
    )
    with pytest.raises(BusinessRuleError, match="already exists"):
        await review_uc.execute(
            CreateReviewCommand(
                submission_id=submission.id,
                type=ReviewType.MANUAL,
                feedback="Duplicate review",
                rank=5.0,
                status=ReviewStatus.FAILED,
            )
        )
