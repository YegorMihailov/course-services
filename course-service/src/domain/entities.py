from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import UUID, uuid4

from src.domain.exceptions import BusinessRuleError


def utc_now() -> datetime:
    """Возвращает текущее время в UTC с таймзоной"""
    return datetime.now(timezone.utc)


class CourseStatus(str, Enum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"
    DRAFT = "DRAFT"


class SubmissionStatus(str, Enum):
    SUBMITTED = "SUBMITTED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ReviewType(str, Enum):
    AUTO = "auto"
    MANUAL = "manual"


class ReviewStatus(str, Enum):
    PASSED = "PASSED"
    FAILED = "FAILED"


class OutboxStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


@dataclass
class CourseEntity:
    title: str
    description: str
    teacher_id: UUID
    status: CourseStatus
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    version: int = 1

    def apply_updates(
        self,
        *,
        title: Optional[str] = None,
        description: Optional[str] = None,
        teacher_id: Optional[UUID] = None,
        status: Optional[CourseStatus] = None,
    ) -> None:
        if title is not None:
            self.title = title
        if description is not None:
            self.description = description
        if teacher_id is not None:
            self.teacher_id = teacher_id
        if status is not None:
            self.status = status
        self.updated_at = utc_now()


@dataclass
class AssignmentEntity:
    title: str
    description: str
    course_id: UUID
    attempts_limit: int
    date_start: date
    date_end: date
    materials_url: str
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    version: int = 1

    def __post_init__(self) -> None:
        self._validate_dates(self.date_start, self.date_end)

    @staticmethod
    def _validate_dates(start: date, end: date) -> None:
        if end < start:
            raise BusinessRuleError(
                "Дата окончания задания не может быть раньше даты начала"
            )

    def apply_updates(
        self,
        *,
        title: Optional[str] = None,
        description: Optional[str] = None,
        course_id: Optional[UUID] = None,
        attempts_limit: Optional[int] = None,
        date_start: Optional[date] = None,
        date_end: Optional[date] = None,
        materials_url: Optional[str] = None,
    ) -> None:
        new_start = date_start if date_start is not None else self.date_start
        new_end = date_end if date_end is not None else self.date_end
        self._validate_dates(new_start, new_end)

        if title is not None:
            self.title = title
        if description is not None:
            self.description = description
        if course_id is not None:
            self.course_id = course_id
        if attempts_limit is not None:
            self.attempts_limit = attempts_limit
        self.date_start = new_start
        self.date_end = new_end
        if materials_url is not None:
            self.materials_url = materials_url
        self.updated_at = utc_now()


@dataclass
class SubmissionEntity:
    assignment_id: UUID
    repository_url: str
    id: UUID = field(default_factory=uuid4)
    submitted_at: datetime = field(default_factory=utc_now)
    status: SubmissionStatus = SubmissionStatus.SUBMITTED
    artifacts_url: Optional[str] = None
    review_id: Optional[UUID] = None
    version: int = 1

    def mark_processing(self) -> None:
        self.status = SubmissionStatus.PROCESSING

    def mark_failed(self) -> None:
        self.status = SubmissionStatus.FAILED

    def complete_verification(
        self,
        *,
        status: SubmissionStatus,
        artifacts_url: Optional[str] = None,
    ) -> None:
        self.status = status
        if artifacts_url is not None:
            self.artifacts_url = artifacts_url

    def attach_review(self, review_id: UUID) -> None:
        if self.review_id is not None:
            raise BusinessRuleError(
                f"Review for submission {self.id} already exists"
            )
        self.review_id = review_id


@dataclass
class ReviewEntity:
    type: ReviewType
    feedback: str
    rank: float
    status: ReviewStatus
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    version: int = 1

    def apply_updates(
        self,
        *,
        type: Optional[ReviewType] = None,
        feedback: Optional[str] = None,
        rank: Optional[float] = None,
        status: Optional[ReviewStatus] = None,
    ) -> None:
        if type is not None:
            self.type = type
        if feedback is not None:
            self.feedback = feedback
        if rank is not None:
            self.rank = rank
        if status is not None:
            self.status = status
        self.updated_at = utc_now()


@dataclass
class OutboxMessage:
    """Сообщение паттерна Transactional Outbox"""

    event_type: str
    payload: dict[str, Any]
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)
    processed_at: Optional[datetime] = None
    status: OutboxStatus = OutboxStatus.PENDING
    error: Optional[str] = None

    def mark_processed(self) -> None:
        self.status = OutboxStatus.PROCESSED
        self.processed_at = utc_now()
        self.error = None

    def mark_failed(self, error: str) -> None:
        self.status = OutboxStatus.FAILED
        self.processed_at = utc_now()
        self.error = error
