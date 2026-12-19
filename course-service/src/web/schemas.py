from datetime import date
from typing import List, Optional
from uuid import UUID

from pydantic import (
    AnyUrl,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
)

from src.domain.entities import (
    CourseStatus,
    ReviewStatus,
    ReviewType,
    SubmissionStatus,
)


class BaseSchemaModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, validate_assignment=True, populate_by_name=True
    )


# Service

class ServiceInfo(BaseSchemaModel):
    healthy: bool = True


# Courses

class CourseCreate(BaseSchemaModel):
    title: str = Field(..., min_length=15, max_length=255)
    description: str = Field(..., min_length=32, max_length=4096)
    teacher_id: UUID
    status: CourseStatus


class CourseUpdate(BaseSchemaModel):
    title: Optional[str] = Field(default=None, min_length=15, max_length=255)
    description: Optional[str] = Field(default=None, min_length=32, max_length=4096)
    teacher_id: Optional[UUID] = None
    status: Optional[CourseStatus] = None


class Course(CourseCreate):
    id: UUID
    created_at: AwareDatetime
    updated_at: AwareDatetime


# Assignments

class AssignmentCreate(BaseSchemaModel):
    title: str
    description: str
    course_id: UUID
    attempts_limit: int = Field(..., ge=3, le=10)
    date_start: date
    date_end: date
    materials_url: AnyUrl


class AssignmentUpdate(BaseSchemaModel):
    title: Optional[str] = None
    description: Optional[str] = None
    course_id: Optional[UUID] = None
    attempts_limit: Optional[int] = Field(default=None, ge=3, le=10)
    date_start: Optional[date] = None
    date_end: Optional[date] = None
    materials_url: Optional[AnyUrl] = None


class Assignment(AssignmentCreate):
    id: UUID
    created_at: AwareDatetime
    updated_at: AwareDatetime


# Submissions

class SubmissionCreate(BaseSchemaModel):
    assignment_id: UUID
    repository_url: AnyUrl


class Submission(SubmissionCreate):
    id: UUID
    submitted_at: AwareDatetime
    status: SubmissionStatus
    artifacts_url: Optional[AnyUrl] = None
    review_id: Optional[UUID] = None


class SubmissionArtifacts(BaseSchemaModel):
    artifacts_url: Optional[AnyUrl] = None


# Reviews

class ReviewCreate(BaseSchemaModel):
    type: ReviewType
    feedback: str
    rank: float = Field(..., ge=0.0, le=10.0)
    status: ReviewStatus


class ReviewUpdate(BaseSchemaModel):
    type: Optional[ReviewType] = None
    feedback: Optional[str] = None
    rank: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    status: Optional[ReviewStatus] = None


class Review(ReviewCreate):
    id: UUID
    created_at: AwareDatetime
    updated_at: AwareDatetime


# Pagination & Lists

class Pagination(BaseSchemaModel):
    offset: int
    limit: int
    total: int


class CourseList(BaseSchemaModel):
    data: List[Course]
    pagination: Pagination


# Error

class ErrorResponse(BaseSchemaModel):
    code: str
    message: str
    status: int
    path: str
    request_id: UUID


# Webhooks

class VerificationWebhookPayload(BaseSchemaModel):
    event_id: UUID
    submission_id: UUID
    status: SubmissionStatus
    artifacts_url: Optional[AnyUrl] = None
    score: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    feedback: Optional[str] = None


class WebhookAckResponse(BaseSchemaModel):
    submission_id: UUID
    status: SubmissionStatus
    duplicate: bool = False
