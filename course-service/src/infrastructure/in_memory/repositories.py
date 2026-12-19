import copy
from datetime import datetime
from typing import Any, List, Optional, Tuple
from uuid import UUID

from src.application.interfaces import (
    AssignmentRepository,
    CourseRepository,
    IdempotencyRepository,
    OutboxRepository,
    ReviewRepository,
    SubmissionRepository,
)
from src.domain.entities import (
    AssignmentEntity,
    CourseEntity,
    OutboxMessage,
    OutboxStatus,
    ReviewEntity,
    SubmissionEntity,
    utc_now,
)
from src.infrastructure.in_memory.state import InMemoryState


class InMemoryCourseRepository(CourseRepository):
    def __init__(self, state: InMemoryState) -> None:
        self._state = state

    async def list(
        self, limit: int = 10, offset: int = 0
    ) -> Tuple[List[CourseEntity], int]:
        items = list(self._state.courses.values())
        return copy.deepcopy(items[offset : offset + limit]), len(items)

    async def get(self, course_id: UUID) -> Optional[CourseEntity]:
        course = self._state.courses.get(course_id)
        return copy.deepcopy(course) if course is not None else None

    async def create(self, course: CourseEntity) -> CourseEntity:
        stored = copy.deepcopy(course)
        self._state.courses[stored.id] = stored
        return copy.deepcopy(stored)

    async def update(self, course: CourseEntity) -> Optional[CourseEntity]:
        if course.id not in self._state.courses:
            return None
        stored = copy.deepcopy(course)
        self._state.courses[stored.id] = stored
        return copy.deepcopy(stored)

    async def delete(self, course_id: UUID) -> bool:
        return self._state.courses.pop(course_id, None) is not None


class InMemoryAssignmentRepository(AssignmentRepository):
    def __init__(self, state: InMemoryState) -> None:
        self._state = state

    async def list(
        self,
        limit: int = 10,
        offset: int = 0,
        course_id: Optional[UUID] = None,
    ) -> List[AssignmentEntity]:
        items = list(self._state.assignments.values())
        if course_id is not None:
            items = [a for a in items if a.course_id == course_id]
        return copy.deepcopy(items[offset : offset + limit])

    async def get(self, assignment_id: UUID) -> Optional[AssignmentEntity]:
        assignment = self._state.assignments.get(assignment_id)
        return copy.deepcopy(assignment) if assignment is not None else None

    async def create(self, assignment: AssignmentEntity) -> AssignmentEntity:
        stored = copy.deepcopy(assignment)
        self._state.assignments[stored.id] = stored
        return copy.deepcopy(stored)

    async def update(
        self, assignment: AssignmentEntity
    ) -> Optional[AssignmentEntity]:
        if assignment.id not in self._state.assignments:
            return None
        stored = copy.deepcopy(assignment)
        self._state.assignments[stored.id] = stored
        return copy.deepcopy(stored)

    async def delete(self, assignment_id: UUID) -> bool:
        return self._state.assignments.pop(assignment_id, None) is not None


class InMemorySubmissionRepository(SubmissionRepository):
    def __init__(self, state: InMemoryState) -> None:
        self._state = state

    async def create(self, submission: SubmissionEntity) -> SubmissionEntity:
        stored = copy.deepcopy(submission)
        self._state.submissions[stored.id] = stored
        return copy.deepcopy(stored)

    async def get(self, submission_id: UUID) -> Optional[SubmissionEntity]:
        sub = self._state.submissions.get(submission_id)
        return copy.deepcopy(sub) if sub is not None else None

    async def update(
        self, submission: SubmissionEntity
    ) -> Optional[SubmissionEntity]:
        if submission.id not in self._state.submissions:
            return None
        stored = copy.deepcopy(submission)
        self._state.submissions[stored.id] = stored
        return copy.deepcopy(stored)


class InMemoryReviewRepository(ReviewRepository):
    def __init__(self, state: InMemoryState) -> None:
        self._state = state

    async def get_by_submission(self, submission_id: UUID) -> Optional[ReviewEntity]:
        review_id = self._state.submission_reviews.get(submission_id)
        if review_id is None:
            return None
        review = self._state.reviews.get(review_id)
        return copy.deepcopy(review) if review is not None else None

    async def create(
        self, submission_id: UUID, review: ReviewEntity
    ) -> ReviewEntity:
        stored = copy.deepcopy(review)
        self._state.reviews[stored.id] = stored
        self._state.submission_reviews[submission_id] = stored.id
        return copy.deepcopy(stored)

    async def update(
        self, submission_id: UUID, review: ReviewEntity
    ) -> Optional[ReviewEntity]:
        review_id = self._state.submission_reviews.get(submission_id)
        if review_id is None or review_id not in self._state.reviews:
            return None
        stored = copy.deepcopy(review)
        self._state.reviews[review_id] = stored
        return copy.deepcopy(stored)


class InMemoryIdempotencyRepository(IdempotencyRepository):
    def __init__(self, state: InMemoryState) -> None:
        self._state = state

    async def get(self, key: str) -> Optional[Any]:
        value = self._state.idempotency.get(key)
        return copy.deepcopy(value) if value is not None else None

    async def save(self, key: str, value: Any) -> None:
        self._state.idempotency[key] = copy.deepcopy(value)
        self._state.idempotency_created_at[key] = utc_now()

    async def delete_older_than(self, cutoff: datetime) -> int:
        expired_keys = [
            key
            for key, created_at in self._state.idempotency_created_at.items()
            if created_at < cutoff
        ]
        for key in expired_keys:
            self._state.idempotency.pop(key, None)
            self._state.idempotency_created_at.pop(key, None)
        return len(expired_keys)


class InMemoryOutboxRepository(OutboxRepository):
    def __init__(self, state: InMemoryState) -> None:
        self._state = state

    async def add(self, message: OutboxMessage) -> OutboxMessage:
        stored = copy.deepcopy(message)
        self._state.outbox[stored.id] = stored
        return copy.deepcopy(stored)

    async def list_pending(self, limit: int = 100) -> List[OutboxMessage]:
        pending = [
            m
            for m in self._state.outbox.values()
            if m.status == OutboxStatus.PENDING
        ]
        return copy.deepcopy(pending[:limit])

    async def list_failed(self, limit: int = 100) -> List[OutboxMessage]:
        failed = [
            m
            for m in self._state.outbox.values()
            if m.status == OutboxStatus.FAILED
        ]
        return copy.deepcopy(failed[:limit])

    async def update(self, message: OutboxMessage) -> None:
        if message.id in self._state.outbox:
            self._state.outbox[message.id] = copy.deepcopy(message)

    async def delete_processed_older_than(self, cutoff: datetime) -> int:
        expired_ids = [
            msg_id
            for msg_id, msg in self._state.outbox.items()
            if msg.status == OutboxStatus.PROCESSED
            and msg.processed_at is not None
            and msg.processed_at < cutoff
        ]
        for msg_id in expired_ids:
            self._state.outbox.pop(msg_id, None)
        return len(expired_ids)
