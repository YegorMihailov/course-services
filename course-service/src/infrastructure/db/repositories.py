from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.exc import StaleDataError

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
)
from src.domain.exceptions import BusinessRuleError, ConflictError
from src.infrastructure.db.models import (
    AssignmentModel,
    CourseModel,
    IdempotencyKeyModel,
    OutboxMessageModel,
    ReviewModel,
    SubmissionModel,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _course_to_entity(model: CourseModel) -> CourseEntity:
    return CourseEntity(
        id=model.id,
        title=model.title,
        description=model.description,
        teacher_id=model.teacher_id,
        status=model.status,
        created_at=_ensure_utc(model.created_at),
        updated_at=_ensure_utc(model.updated_at),
        version=model.version,
    )


def _assignment_to_entity(model: AssignmentModel) -> AssignmentEntity:
    return AssignmentEntity(
        id=model.id,
        title=model.title,
        description=model.description,
        course_id=model.course_id,
        attempts_limit=model.attempts_limit,
        date_start=model.date_start,
        date_end=model.date_end,
        materials_url=model.materials_url,
        created_at=_ensure_utc(model.created_at),
        updated_at=_ensure_utc(model.updated_at),
        version=model.version,
    )


def _submission_to_entity(
    model: SubmissionModel, review_id: Optional[UUID] = None
) -> SubmissionEntity:
    return SubmissionEntity(
        id=model.id,
        assignment_id=model.assignment_id,
        repository_url=model.repository_url,
        submitted_at=_ensure_utc(model.submitted_at),
        status=model.status,
        artifacts_url=model.artifacts_url,
        review_id=review_id,
        version=model.version,
    )


def _review_to_entity(model: ReviewModel) -> ReviewEntity:
    return ReviewEntity(
        id=model.id,
        type=model.type,
        feedback=model.feedback,
        rank=model.rank,
        status=model.status,
        created_at=_ensure_utc(model.created_at),
        updated_at=_ensure_utc(model.updated_at),
        version=model.version,
    )


def _outbox_to_entity(model: OutboxMessageModel) -> OutboxMessage:
    processed_at = (
        _ensure_utc(model.processed_at) if model.processed_at is not None else None
    )
    return OutboxMessage(
        id=model.id,
        event_type=model.event_type,
        payload=dict(model.payload),
        created_at=_ensure_utc(model.created_at),
        processed_at=processed_at,
        status=model.status,
        error=model.error,
    )


class SqlAlchemyCourseRepository(CourseRepository):
    """Асинхронный репозиторий курсов на базе SQLAlchemy"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self, limit: int = 10, offset: int = 0
    ) -> Tuple[List[CourseEntity], int]:
        total_stmt = select(func.count()).select_from(CourseModel)
        total = int((await self._session.scalar(total_stmt)) or 0)

        stmt = (
            select(CourseModel)
            .order_by(CourseModel.created_at, CourseModel.id)
            .offset(offset)
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_course_to_entity(row) for row in rows], total

    async def list_with_assignments(
        self, limit: int = 10, offset: int = 0
    ) -> List[Tuple[CourseEntity, List[AssignmentEntity]]]:
        """Загружает курсы вместе с заданиями одним пакетом без проблемы N+1"""
        stmt = (
            select(CourseModel)
            .options(selectinload(CourseModel.assignments))
            .order_by(CourseModel.created_at, CourseModel.id)
            .offset(offset)
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return [
            (
                _course_to_entity(course),
                [_assignment_to_entity(item) for item in course.assignments],
            )
            for course in rows
        ]

    async def get(self, course_id: UUID) -> Optional[CourseEntity]:
        stmt = select(CourseModel).where(CourseModel.id == course_id)
        model = await self._session.scalar(stmt)
        return _course_to_entity(model) if model is not None else None

    async def create(self, course: CourseEntity) -> CourseEntity:
        model = CourseModel(
            id=course.id,
            title=course.title,
            description=course.description,
            teacher_id=course.teacher_id,
            status=course.status,
            created_at=course.created_at,
            updated_at=course.updated_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"Course {course.id} already exists") from exc
        return _course_to_entity(model)

    async def update(self, course: CourseEntity) -> Optional[CourseEntity]:
        stmt = select(CourseModel).where(CourseModel.id == course.id)
        model = await self._session.scalar(stmt)
        if model is None:
            return None
        if model.version != course.version:
            raise ConflictError(f"Course {course.id} was modified concurrently")

        model.title = course.title
        model.description = course.description
        model.teacher_id = course.teacher_id
        model.status = course.status
        model.updated_at = course.updated_at
        try:
            await self._session.flush()
        except StaleDataError as exc:
            raise ConflictError(
                f"Course {course.id} was modified concurrently"
            ) from exc
        return _course_to_entity(model)

    async def delete(self, course_id: UUID) -> bool:
        stmt = select(CourseModel).where(CourseModel.id == course_id)
        model = await self._session.scalar(stmt)
        if model is None:
            return False
        await self._session.delete(model)
        await self._session.flush()
        return True


class SqlAlchemyAssignmentRepository(AssignmentRepository):
    """Асинхронный репозиторий заданий на базе SQLAlchemy"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self,
        limit: int = 10,
        offset: int = 0,
        course_id: Optional[UUID] = None,
    ) -> List[AssignmentEntity]:
        stmt = select(AssignmentModel)
        if course_id is not None:
            stmt = stmt.where(AssignmentModel.course_id == course_id)
        stmt = (
            stmt.order_by(AssignmentModel.created_at, AssignmentModel.id)
            .offset(offset)
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_assignment_to_entity(row) for row in rows]

    async def get(self, assignment_id: UUID) -> Optional[AssignmentEntity]:
        stmt = select(AssignmentModel).where(AssignmentModel.id == assignment_id)
        model = await self._session.scalar(stmt)
        return _assignment_to_entity(model) if model is not None else None

    async def create(self, assignment: AssignmentEntity) -> AssignmentEntity:
        model = AssignmentModel(
            id=assignment.id,
            course_id=assignment.course_id,
            title=assignment.title,
            description=assignment.description,
            attempts_limit=assignment.attempts_limit,
            date_start=assignment.date_start,
            date_end=assignment.date_end,
            materials_url=assignment.materials_url,
            created_at=assignment.created_at,
            updated_at=assignment.updated_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise BusinessRuleError(
                f"Cannot create assignment for course {assignment.course_id}"
            ) from exc
        return _assignment_to_entity(model)

    async def update(
        self, assignment: AssignmentEntity
    ) -> Optional[AssignmentEntity]:
        stmt = select(AssignmentModel).where(AssignmentModel.id == assignment.id)
        model = await self._session.scalar(stmt)
        if model is None:
            return None
        if model.version != assignment.version:
            raise ConflictError(
                f"Assignment {assignment.id} was modified concurrently"
            )

        model.title = assignment.title
        model.description = assignment.description
        model.course_id = assignment.course_id
        model.attempts_limit = assignment.attempts_limit
        model.date_start = assignment.date_start
        model.date_end = assignment.date_end
        model.materials_url = assignment.materials_url
        model.updated_at = assignment.updated_at
        try:
            await self._session.flush()
        except StaleDataError as exc:
            raise ConflictError(
                f"Assignment {assignment.id} was modified concurrently"
            ) from exc
        except IntegrityError as exc:
            raise BusinessRuleError(
                f"Course {assignment.course_id} does not exist"
            ) from exc
        return _assignment_to_entity(model)

    async def delete(self, assignment_id: UUID) -> bool:
        stmt = select(AssignmentModel).where(AssignmentModel.id == assignment_id)
        model = await self._session.scalar(stmt)
        if model is None:
            return False
        await self._session.delete(model)
        await self._session.flush()
        return True


class SqlAlchemySubmissionRepository(SubmissionRepository):
    """Асинхронный репозиторий сдач решений на базе SQLAlchemy"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, submission: SubmissionEntity) -> SubmissionEntity:
        model = SubmissionModel(
            id=submission.id,
            assignment_id=submission.assignment_id,
            repository_url=submission.repository_url,
            submitted_at=submission.submitted_at,
            status=submission.status,
            artifacts_url=submission.artifacts_url,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise BusinessRuleError(
                f"Cannot create submission for assignment {submission.assignment_id}"
            ) from exc
        return _submission_to_entity(model, review_id=None)

    async def get(self, submission_id: UUID) -> Optional[SubmissionEntity]:
        stmt = (
            select(SubmissionModel)
            .options(selectinload(SubmissionModel.review))
            .where(SubmissionModel.id == submission_id)
        )
        model = await self._session.scalar(stmt)
        if model is None:
            return None
        review_id = model.review.id if model.review is not None else None
        return _submission_to_entity(model, review_id=review_id)

    async def update(
        self, submission: SubmissionEntity
    ) -> Optional[SubmissionEntity]:
        stmt = (
            select(SubmissionModel)
            .options(selectinload(SubmissionModel.review))
            .where(SubmissionModel.id == submission.id)
        )
        model = await self._session.scalar(stmt)
        if model is None:
            return None
        if model.version != submission.version:
            raise ConflictError(
                f"Submission {submission.id} was modified concurrently"
            )

        model.status = submission.status
        model.artifacts_url = submission.artifacts_url
        try:
            await self._session.flush()
        except StaleDataError as exc:
            raise ConflictError(
                f"Submission {submission.id} was modified concurrently"
            ) from exc
        review_id = (
            model.review.id if model.review is not None else submission.review_id
        )
        return _submission_to_entity(model, review_id=review_id)


class SqlAlchemyReviewRepository(ReviewRepository):
    """Асинхронный репозиторий рецензий на базе SQLAlchemy"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_submission(self, submission_id: UUID) -> Optional[ReviewEntity]:
        stmt = select(ReviewModel).where(ReviewModel.submission_id == submission_id)
        model = await self._session.scalar(stmt)
        return _review_to_entity(model) if model is not None else None

    async def create(
        self, submission_id: UUID, review: ReviewEntity
    ) -> ReviewEntity:
        model = ReviewModel(
            id=review.id,
            submission_id=submission_id,
            type=review.type,
            feedback=review.feedback,
            rank=review.rank,
            status=review.status,
            created_at=review.created_at,
            updated_at=review.updated_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"Review for submission {submission_id} already exists"
            ) from exc
        return _review_to_entity(model)

    async def update(
        self, submission_id: UUID, review: ReviewEntity
    ) -> Optional[ReviewEntity]:
        stmt = select(ReviewModel).where(ReviewModel.submission_id == submission_id)
        model = await self._session.scalar(stmt)
        if model is None:
            return None
        if model.version != review.version:
            raise ConflictError(
                f"Review for submission {submission_id} was modified concurrently"
            )

        model.type = review.type
        model.feedback = review.feedback
        model.rank = review.rank
        model.status = review.status
        model.updated_at = review.updated_at
        try:
            await self._session.flush()
        except StaleDataError as exc:
            raise ConflictError(
                f"Review for submission {submission_id} was modified concurrently"
            ) from exc
        return _review_to_entity(model)


class SqlAlchemyIdempotencyRepository(IdempotencyRepository):
    """Асинхронный репозиторий ключей идемпотентности на базе SQLAlchemy"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, key: str) -> Optional[Any]:
        stmt = select(IdempotencyKeyModel).where(IdempotencyKeyModel.key == key)
        record = await self._session.scalar(stmt)
        if record is None:
            return None

        if record.entity_type == "course":
            course = await self._session.get(CourseModel, record.entity_id)
            return _course_to_entity(course) if course is not None else None
        if record.entity_type == "assignment":
            assignment = await self._session.get(AssignmentModel, record.entity_id)
            return _assignment_to_entity(assignment) if assignment is not None else None
        if record.entity_type == "submission":
            sub_stmt = (
                select(SubmissionModel)
                .options(selectinload(SubmissionModel.review))
                .where(SubmissionModel.id == record.entity_id)
            )
            submission = await self._session.scalar(sub_stmt)
            if submission is None:
                return None
            review_id = submission.review.id if submission.review is not None else None
            return _submission_to_entity(submission, review_id=review_id)
        if record.entity_type == "webhook_event":
            return record.entity_id
        return None

    async def save(self, key: str, value: Any) -> None:
        if isinstance(value, CourseEntity):
            entity_type = "course"
            entity_id = value.id
        elif isinstance(value, AssignmentEntity):
            entity_type = "assignment"
            entity_id = value.id
        elif isinstance(value, SubmissionEntity):
            entity_type = "submission"
            entity_id = value.id
        elif isinstance(value, UUID):
            entity_type = "webhook_event"
            entity_id = value
        else:
            raise BusinessRuleError("Unsupported idempotent entity type")

        record = IdempotencyKeyModel(
            key=key,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        self._session.add(record)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"Idempotency key {key} conflict") from exc

    async def delete_older_than(self, cutoff: datetime) -> int:
        stmt = delete(IdempotencyKeyModel).where(
            IdempotencyKeyModel.created_at < cutoff
        )
        result = await self._session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)


class SqlAlchemyOutboxRepository(OutboxRepository):
    """Асинхронный репозиторий сообщений Transactional Outbox на базе SQLAlchemy"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, message: OutboxMessage) -> OutboxMessage:
        model = OutboxMessageModel(
            id=message.id,
            event_type=message.event_type,
            payload=dict(message.payload),
            status=message.status,
            error=message.error,
            created_at=message.created_at,
            processed_at=message.processed_at,
        )
        self._session.add(model)
        await self._session.flush()
        return _outbox_to_entity(model)

    async def list_pending(self, limit: int = 100) -> List[OutboxMessage]:
        stmt = (
            select(OutboxMessageModel)
            .where(OutboxMessageModel.status == OutboxStatus.PENDING)
            .order_by(OutboxMessageModel.created_at, OutboxMessageModel.id)
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_outbox_to_entity(row) for row in rows]

    async def list_failed(self, limit: int = 100) -> List[OutboxMessage]:
        stmt = (
            select(OutboxMessageModel)
            .where(OutboxMessageModel.status == OutboxStatus.FAILED)
            .order_by(OutboxMessageModel.created_at, OutboxMessageModel.id)
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_outbox_to_entity(row) for row in rows]

    async def update(self, message: OutboxMessage) -> None:
        stmt = select(OutboxMessageModel).where(OutboxMessageModel.id == message.id)
        model = await self._session.scalar(stmt)
        if model is None:
            return
        model.status = message.status
        model.error = message.error
        model.processed_at = message.processed_at
        await self._session.flush()

    async def delete_processed_older_than(self, cutoff: datetime) -> int:
        stmt = delete(OutboxMessageModel).where(
            OutboxMessageModel.status == OutboxStatus.PROCESSED,
            OutboxMessageModel.processed_at.is_not(None),
            OutboxMessageModel.processed_at < cutoff,
        )
        result = await self._session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)
