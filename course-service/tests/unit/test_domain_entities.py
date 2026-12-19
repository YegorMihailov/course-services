from datetime import date, timedelta
from uuid import uuid4

import pytest

from src.domain.entities import (
    AssignmentEntity,
    CourseEntity,
    CourseStatus,
    OutboxMessage,
    OutboxStatus,
    ReviewEntity,
    ReviewStatus,
    ReviewType,
    SubmissionEntity,
    SubmissionStatus,
)
from src.domain.exceptions import BusinessRuleError, DomainError

pytestmark = pytest.mark.unit


def test_course_entity_apply_updates_all_fields():
    course = CourseEntity(
        title="Initial Course Title",
        description="Initial description long enough for domain checks",
        teacher_id=uuid4(),
        status=CourseStatus.DRAFT,
    )
    previous_updated = course.updated_at
    new_teacher = uuid4()

    course.apply_updates(
        title="Updated Course Title",
        description="Updated course description long enough for checks",
        teacher_id=new_teacher,
        status=CourseStatus.ACTIVE,
    )

    assert course.title == "Updated Course Title"
    assert course.description == "Updated course description long enough for checks"
    assert course.teacher_id == new_teacher
    assert course.status == CourseStatus.ACTIVE
    assert course.updated_at >= previous_updated


def test_course_entity_apply_updates_partial():
    teacher_id = uuid4()
    course = CourseEntity(
        title="Initial Course Title",
        description="Initial description long enough for domain checks",
        teacher_id=teacher_id,
        status=CourseStatus.ACTIVE,
    )
    course.apply_updates(title="Only Title Changed")
    assert course.title == "Only Title Changed"
    assert course.teacher_id == teacher_id
    assert course.status == CourseStatus.ACTIVE


def test_assignment_entity_accepts_same_start_and_end_date():
    assignment = AssignmentEntity(
        title="Single Day Assignment",
        description="Description",
        course_id=uuid4(),
        attempts_limit=3,
        date_start=date(2026, 9, 1),
        date_end=date(2026, 9, 1),
        materials_url="https://example.com/day",
    )
    assert assignment.date_start == assignment.date_end


def test_assignment_entity_rejects_end_before_start():
    with pytest.raises(BusinessRuleError):
        AssignmentEntity(
            title="Invalid Assignment",
            description="Description",
            course_id=uuid4(),
            attempts_limit=3,
            date_start=date(2026, 10, 2),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/invalid",
        )


def test_assignment_entity_apply_updates_all_fields():
    new_course_id = uuid4()
    assignment = AssignmentEntity(
        title="Old Title",
        description="Old Description",
        course_id=uuid4(),
        attempts_limit=3,
        date_start=date(2026, 9, 1),
        date_end=date(2026, 9, 10),
        materials_url="https://example.com/old",
    )
    assignment.apply_updates(
        title="New Title",
        description="New Description",
        course_id=new_course_id,
        attempts_limit=7,
        date_start=date(2026, 9, 2),
        date_end=date(2026, 9, 20),
        materials_url="https://example.com/new",
    )
    assert assignment.title == "New Title"
    assert assignment.description == "New Description"
    assert assignment.course_id == new_course_id
    assert assignment.attempts_limit == 7
    assert assignment.date_start == date(2026, 9, 2)
    assert assignment.date_end == date(2026, 9, 20)
    assert assignment.materials_url == "https://example.com/new"


def test_assignment_entity_apply_updates_rejects_invalid_dates_without_mutation():
    assignment = AssignmentEntity(
        title="Stable Assignment",
        description="Stable Description",
        course_id=uuid4(),
        attempts_limit=5,
        date_start=date(2026, 9, 10),
        date_end=date(2026, 9, 20),
        materials_url="https://example.com/stable",
    )
    with pytest.raises(BusinessRuleError):
        assignment.apply_updates(
            title="Should Not Apply",
            date_end=assignment.date_start - timedelta(days=1),
        )
    assert assignment.title == "Stable Assignment"
    assert assignment.date_end == date(2026, 9, 20)


def test_submission_entity_status_transitions():
    submission = SubmissionEntity(
        assignment_id=uuid4(),
        repository_url="https://github.com/student/repo",
    )
    assert submission.status == SubmissionStatus.SUBMITTED

    submission.mark_processing()
    assert submission.status == SubmissionStatus.PROCESSING

    submission.mark_failed()
    assert submission.status == SubmissionStatus.FAILED

    submission.complete_verification(
        status=SubmissionStatus.COMPLETED,
        artifacts_url="https://artifacts.example.com/1",
    )
    assert submission.status == SubmissionStatus.COMPLETED
    assert submission.artifacts_url == "https://artifacts.example.com/1"


def test_submission_entity_complete_verification_keeps_existing_artifacts():
    submission = SubmissionEntity(
        assignment_id=uuid4(),
        repository_url="https://github.com/student/repo",
        artifacts_url="https://artifacts.example.com/existing",
    )
    submission.complete_verification(status=SubmissionStatus.FAILED, artifacts_url=None)
    assert submission.status == SubmissionStatus.FAILED
    assert submission.artifacts_url == "https://artifacts.example.com/existing"


def test_submission_entity_attach_review_blocks_duplicate():
    submission = SubmissionEntity(
        assignment_id=uuid4(),
        repository_url="https://github.com/student/repo",
    )
    review_id = uuid4()
    submission.attach_review(review_id)
    assert submission.review_id == review_id

    with pytest.raises(BusinessRuleError):
        submission.attach_review(uuid4())


def test_review_entity_apply_updates_all_fields():
    review = ReviewEntity(
        type=ReviewType.AUTO,
        feedback="Initial",
        rank=5.0,
        status=ReviewStatus.FAILED,
    )
    review.apply_updates(
        type=ReviewType.MANUAL,
        feedback="Approved",
        rank=9.5,
        status=ReviewStatus.PASSED,
    )
    assert review.type == ReviewType.MANUAL
    assert review.feedback == "Approved"
    assert review.rank == 9.5
    assert review.status == ReviewStatus.PASSED


def test_outbox_message_transitions_clear_error_on_processed():
    msg = OutboxMessage(event_type="submission.created", payload={"id": "1"})
    assert msg.status == OutboxStatus.PENDING

    msg.mark_failed("Network timeout")
    assert msg.status == OutboxStatus.FAILED
    assert msg.error == "Network timeout"
    assert msg.processed_at is not None

    msg.mark_processed()
    assert msg.status == OutboxStatus.PROCESSED
    assert msg.error is None
    assert msg.processed_at is not None


def test_domain_error_default_and_custom_code():
    default_err = DomainError("boom")
    assert default_err.code == "DomainError"
    assert default_err.message == "boom"

    custom_err = DomainError("boom", code="CUSTOM_CODE")
    assert custom_err.code == "CUSTOM_CODE"
