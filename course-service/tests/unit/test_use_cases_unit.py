from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest

from src.application.use_cases import (
    CheckSubmissionPlagiarismUseCase,
    CreateAssignmentCommand,
    CreateAssignmentUseCase,
    CreateCourseCommand,
    CreateCourseUseCase,
    CreateReviewCommand,
    CreateSubmissionCommand,
    CreateSubmissionReviewUseCase,
    CreateSubmissionUseCase,
    DeleteAssignmentUseCase,
    DeleteCourseUseCase,
    GetAssignmentUseCase,
    GetCourseUseCase,
    GetSubmissionArtifactsUseCase,
    GetSubmissionReviewUseCase,
    GetSubmissionUseCase,
    HandleVerificationWebhookCommand,
    HandleVerificationWebhookUseCase,
    ListAssignmentsQuery,
    ListAssignmentsUseCase,
    ListCoursesQuery,
    ListCoursesUseCase,
    ProcessOutboxUseCase,
    UpdateAssignmentCommand,
    UpdateAssignmentUseCase,
    UpdateCourseCommand,
    UpdateCourseUseCase,
    UpdateReviewCommand,
    UpdateSubmissionReviewUseCase,
)
from src.domain.entities import (
    CourseStatus,
    OutboxMessage,
    OutboxStatus,
    ReviewStatus,
    ReviewType,
    SubmissionStatus,
)
from src.domain.exceptions import BusinessRuleError, NotFoundError
from src.infrastructure import InMemoryStore, InMemoryUnitOfWork
from src.infrastructure.cache import InMemoryCacheAdapter

pytestmark = pytest.mark.unit


class _NoOpVerificationGateway:
    async def verify_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        return {"status": "PROCESSING", "processed": True}


class _DegradedPlagiarismGateway:
    def __init__(self) -> None:
        self.calls = 0

    async def check_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        self.calls += 1
        return {"status": "DEGRADED", "similarity": None, "degraded": True}


async def _seed_course_and_assignment(uow: InMemoryUnitOfWork):
    course = await CreateCourseUseCase(uow).execute(
        CreateCourseCommand(
            title="Unit Test Architecture Course",
            description="Course description with more than thirty two chars",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assignment = await CreateAssignmentUseCase(uow).execute(
        CreateAssignmentCommand(
            title="Unit Assignment",
            description="Assignment description",
            course_id=course.id,
            attempts_limit=4,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/materials",
            idempotency_key=uuid4(),
        )
    )
    return course, assignment


@pytest.mark.asyncio
async def test_course_use_cases_not_found_errors():
    uow = InMemoryUnitOfWork(InMemoryStore())
    missing_id = uuid4()

    with pytest.raises(NotFoundError):
        await GetCourseUseCase(uow).execute(missing_id)
    with pytest.raises(NotFoundError):
        await UpdateCourseUseCase(uow).execute(
            UpdateCourseCommand(course_id=missing_id, title="Updated")
        )
    with pytest.raises(NotFoundError):
        await DeleteCourseUseCase(uow).execute(missing_id)


@pytest.mark.asyncio
async def test_create_course_use_case_idempotency():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    key = uuid4()
    cmd = CreateCourseCommand(
        title="Idempotent Course Title",
        description="Course description with more than thirty two chars",
        teacher_id=uuid4(),
        status=CourseStatus.ACTIVE,
        idempotency_key=key,
    )
    first = await CreateCourseUseCase(uow).execute(cmd)
    second = await CreateCourseUseCase(uow).execute(cmd)
    assert first.id == second.id
    assert len(store.state.courses) == 1


@pytest.mark.asyncio
async def test_list_courses_pagination():
    uow = InMemoryUnitOfWork(InMemoryStore())
    for idx in range(3):
        await CreateCourseUseCase(uow).execute(
            CreateCourseCommand(
                title=f"Course Title Number {idx}",
                description="Course description with more than thirty two chars",
                teacher_id=uuid4(),
                status=CourseStatus.ACTIVE,
                idempotency_key=uuid4(),
            )
        )
    items, total = await ListCoursesUseCase(uow).execute(
        ListCoursesQuery(limit=2, offset=1)
    )
    assert total == 3
    assert len(items) == 2


@pytest.mark.asyncio
async def test_assignment_use_cases_validation_and_not_found():
    uow = InMemoryUnitOfWork(InMemoryStore())
    course, assignment = await _seed_course_and_assignment(uow)
    missing_id = uuid4()

    with pytest.raises(BusinessRuleError):
        await CreateAssignmentUseCase(uow).execute(
            CreateAssignmentCommand(
                title="Orphan Assignment",
                description="Missing parent course",
                course_id=missing_id,
                attempts_limit=3,
                date_start=date(2026, 9, 1),
                date_end=date(2026, 9, 10),
                materials_url="https://example.com/orphan",
                idempotency_key=uuid4(),
            )
        )

    with pytest.raises(NotFoundError):
        await GetAssignmentUseCase(uow).execute(missing_id)
    with pytest.raises(NotFoundError):
        await DeleteAssignmentUseCase(uow).execute(missing_id)
    with pytest.raises(BusinessRuleError):
        await UpdateAssignmentUseCase(uow).execute(
            UpdateAssignmentCommand(assignment_id=assignment.id, course_id=missing_id)
        )
    with pytest.raises(NotFoundError):
        await UpdateAssignmentUseCase(uow).execute(
            UpdateAssignmentCommand(assignment_id=missing_id, title="Nope")
        )

    filtered = await ListAssignmentsUseCase(uow).execute(
        ListAssignmentsQuery(limit=10, offset=0, course_id=course.id)
    )
    assert len(filtered) == 1
    empty = await ListAssignmentsUseCase(uow).execute(
        ListAssignmentsQuery(limit=10, offset=0, course_id=missing_id)
    )
    assert empty == []


@pytest.mark.asyncio
async def test_create_assignment_use_case_idempotency():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    course, _ = await _seed_course_and_assignment(uow)
    key = uuid4()
    cmd = CreateAssignmentCommand(
        title="Idempotent Assignment",
        description="Description",
        course_id=course.id,
        attempts_limit=3,
        date_start=date(2026, 9, 1),
        date_end=date(2026, 9, 5),
        materials_url="https://example.com/idem",
        idempotency_key=key,
    )
    first = await CreateAssignmentUseCase(uow).execute(cmd)
    second = await CreateAssignmentUseCase(uow).execute(cmd)
    assert first.id == second.id
    assert len(store.state.assignments) == 2


@pytest.mark.asyncio
async def test_submission_use_cases_errors_and_idempotency():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    missing_id = uuid4()

    with pytest.raises(BusinessRuleError):
        await CreateSubmissionUseCase(uow).execute(
            CreateSubmissionCommand(
                assignment_id=missing_id,
                repository_url="https://github.com/student/missing",
                idempotency_key=uuid4(),
            )
        )
    with pytest.raises(NotFoundError):
        await GetSubmissionUseCase(uow).execute(missing_id)
    with pytest.raises(NotFoundError):
        await GetSubmissionArtifactsUseCase(uow).execute(missing_id)

    _, assignment = await _seed_course_and_assignment(uow)
    key = uuid4()
    cmd = CreateSubmissionCommand(
        assignment_id=assignment.id,
        repository_url="https://github.com/student/idem",
        idempotency_key=key,
    )
    first = await CreateSubmissionUseCase(uow).execute(cmd)
    second = await CreateSubmissionUseCase(uow).execute(cmd)
    assert first.id == second.id
    assert len(store.state.submissions) == 1
    assert await GetSubmissionArtifactsUseCase(uow).execute(first.id) is None


@pytest.mark.asyncio
async def test_review_use_cases_not_found_and_update():
    uow = InMemoryUnitOfWork(InMemoryStore())
    missing_id = uuid4()

    with pytest.raises(NotFoundError):
        await GetSubmissionReviewUseCase(uow).execute(missing_id)
    with pytest.raises(NotFoundError):
        await CreateSubmissionReviewUseCase(uow).execute(
            CreateReviewCommand(
                submission_id=missing_id,
                type=ReviewType.MANUAL,
                feedback="Missing",
                rank=5.0,
                status=ReviewStatus.FAILED,
            )
        )
    with pytest.raises(NotFoundError):
        await UpdateSubmissionReviewUseCase(uow).execute(
            UpdateReviewCommand(submission_id=missing_id, rank=8.0)
        )

    _, assignment = await _seed_course_and_assignment(uow)
    sub = await CreateSubmissionUseCase(uow).execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/review",
            idempotency_key=uuid4(),
        )
    )
    created = await CreateSubmissionReviewUseCase(uow).execute(
        CreateReviewCommand(
            submission_id=sub.id,
            type=ReviewType.MANUAL,
            feedback="Good",
            rank=8.0,
            status=ReviewStatus.PASSED,
        )
    )
    updated = await UpdateSubmissionReviewUseCase(uow).execute(
        UpdateReviewCommand(submission_id=sub.id, rank=10.0, feedback="Perfect")
    )
    assert updated.id == created.id
    assert updated.rank == 10.0
    assert updated.feedback == "Perfect"


@pytest.mark.asyncio
async def test_webhook_use_case_validation_and_deduplication():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    _, assignment = await _seed_course_and_assignment(uow)
    sub = await CreateSubmissionUseCase(uow).execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/webhook",
            idempotency_key=uuid4(),
        )
    )
    uc = HandleVerificationWebhookUseCase(uow)

    with pytest.raises(NotFoundError):
        await uc.execute(
            HandleVerificationWebhookCommand(
                event_id=uuid4(),
                submission_id=uuid4(),
                status=SubmissionStatus.COMPLETED,
            )
        )
    with pytest.raises(BusinessRuleError):
        await uc.execute(
            HandleVerificationWebhookCommand(
                event_id=uuid4(),
                submission_id=sub.id,
                status=SubmissionStatus.SUBMITTED,
            )
        )

    event_id = uuid4()
    res1 = await uc.execute(
        HandleVerificationWebhookCommand(
            event_id=event_id,
            submission_id=sub.id,
            status=SubmissionStatus.COMPLETED,
            artifacts_url="https://artifacts.example.com/ok",
            score=9.0,
            feedback="Passed",
        )
    )
    res2 = await uc.execute(
        HandleVerificationWebhookCommand(
            event_id=event_id,
            submission_id=sub.id,
            status=SubmissionStatus.COMPLETED,
        )
    )
    assert res1.duplicate is False
    assert res2.duplicate is True
    assert len(store.state.reviews) == 1


@pytest.mark.asyncio
async def test_plagiarism_use_case_missing_and_degraded_allows_retry():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    gateway = _DegradedPlagiarismGateway()
    uc = CheckSubmissionPlagiarismUseCase(uow=uow, plagiarism_gateway=gateway)

    with pytest.raises(NotFoundError):
        await uc.execute(uuid4())

    _, assignment = await _seed_course_and_assignment(uow)
    sub = await CreateSubmissionUseCase(uow).execute(
        CreateSubmissionCommand(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/plag",
            idempotency_key=uuid4(),
        )
    )
    first = await uc.execute(sub.id)
    second = await uc.execute(sub.id)
    assert first["status"] == "DEGRADED"
    assert second["status"] == "DEGRADED"
    assert gateway.calls == 2


@pytest.mark.asyncio
async def test_process_outbox_empty_and_unknown_event():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    processor = ProcessOutboxUseCase(
        uow=uow, verification_gateway=_NoOpVerificationGateway()
    )
    assert await processor.execute() == 0

    msg = OutboxMessage(event_type="custom.event", payload={"foo": "bar"})
    async with uow:
        await uow.outbox.add(msg)
        await uow.commit()

    processed = await processor.execute()
    assert processed == 1
    assert store.state.outbox[msg.id].status == OutboxStatus.PROCESSED


@pytest.mark.asyncio
async def test_course_cache_invalidation_on_create_update_delete():
    store = InMemoryStore()
    uow = InMemoryUnitOfWork(store)
    cache = InMemoryCacheAdapter()

    course = await CreateCourseUseCase(uow, cache=cache).execute(
        CreateCourseCommand(
            title="Cached Unit Course Title",
            description="Course description with more than thirty two chars",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
            idempotency_key=uuid4(),
        )
    )
    assert await cache.get("courses:list:version") == "1"

    loaded = await GetCourseUseCase(uow, cache=cache).execute(course.id)
    assert loaded.id == course.id
    assert await cache.get(f"course:{course.id}") is not None

    await UpdateCourseUseCase(uow, cache=cache).execute(
        UpdateCourseCommand(course_id=course.id, title="Updated Unit Course Title")
    )
    assert await cache.get(f"course:{course.id}") is None
    assert await cache.get("courses:list:version") == "2"

    await DeleteCourseUseCase(uow, cache=cache).execute(course.id)
    assert await cache.get("courses:list:version") == "3"
