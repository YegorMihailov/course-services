import asyncio
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple
from uuid import UUID, uuid4

from src.web.schemas import (
    Assignment,
    AssignmentCreate,
    AssignmentUpdate,
    Course,
    CourseCreate,
    CourseUpdate,
    Review,
    ReviewCreate,
    ReviewUpdate,
    Submission,
    SubmissionArtifacts,
    SubmissionCreate,
    SubmissionStatus,
)


def _now() -> datetime:
    """Возвращает текущее время в UTC с таймзоной (AwareDatetime)."""
    return datetime.now(timezone.utc)


class Storage:
    """Хранилище данных в оперативной памяти (In-Memory).

    Использует хэш-таблицы (dict) для доступа по ключу за O(1) и примитивы
    синхронизации asyncio.Lock для защиты от состояний гонки (race conditions).
    """

    def __init__(self) -> None:
        # Основные структуры данных
        self._courses: dict[UUID, Course] = {}
        self._assignments: dict[UUID, Assignment] = {}
        self._submissions: dict[UUID, Submission] = {}
        self._reviews: dict[UUID, Review] = {}

        # Индекс связи 1-к-1: submission_id -> review_id
        self._submission_reviews: dict[UUID, UUID] = {}

        # Кэш ключей идемпотентности: idempotency_key -> сохранённый объект
        self._idempotency: dict[UUID, Any] = {}

        # Примитивы синхронизации (asyncio.Lock)
        self._courses_lock = asyncio.Lock()
        self._assignments_lock = asyncio.Lock()
        self._submissions_lock = asyncio.Lock()
        self._reviews_lock = asyncio.Lock()
        self._idempotency_lock = asyncio.Lock()

    # ── Идемпотентность ──────────────────────────────────────────────────

    async def get_idempotent_result(self, key: UUID) -> Optional[Any]:
        async with self._idempotency_lock:
            return self._idempotency.get(key)

    async def save_idempotent_result(self, key: UUID, value: Any) -> None:
        async with self._idempotency_lock:
            self._idempotency[key] = value

    # ── Курсы (Courses) ──────────────────────────────────────────────────

    async def list_courses(
        self, limit: int = 10, offset: int = 0
    ) -> Tuple[List[Course], int]:
        async with self._courses_lock:
            all_courses = list(self._courses.values())
            total = len(all_courses)
            return all_courses[offset : offset + limit], total

    async def get_course(self, course_id: UUID) -> Optional[Course]:
        async with self._courses_lock:
            return self._courses.get(course_id)

    async def create_course(
        self, data: CourseCreate, idempotency_key: Optional[UUID] = None
    ) -> Course:
        if idempotency_key:
            cached = await self.get_idempotent_result(idempotency_key)
            if cached and isinstance(cached, Course):
                return cached

        async with self._courses_lock:
            now = _now()
            course = Course(
                id=uuid4(),
                created_at=now,
                updated_at=now,
                **data.model_dump(),
            )
            self._courses[course.id] = course

        if idempotency_key:
            await self.save_idempotent_result(idempotency_key, course)

        return course

    async def update_course(
        self, course_id: UUID, data: CourseUpdate
    ) -> Optional[Course]:
        async with self._courses_lock:
            course = self._courses.get(course_id)
            if course is None:
                return None

            updates = data.model_dump(exclude_unset=True)
            updated = course.model_copy(update={**updates, "updated_at": _now()})
            self._courses[course_id] = updated
            return updated

    async def delete_course(self, course_id: UUID) -> bool:
        async with self._courses_lock:
            return self._courses.pop(course_id, None) is not None

    # ── Задания (Assignments) ────────────────────────────────────────────

    async def list_assignments(
        self,
        limit: int = 10,
        offset: int = 0,
        course_id: Optional[UUID] = None,
    ) -> List[Assignment]:
        async with self._assignments_lock:
            items = list(self._assignments.values())
            if course_id is not None:
                items = [a for a in items if a.course_id == course_id]
            return items[offset : offset + limit]

    async def get_assignment(self, assignment_id: UUID) -> Optional[Assignment]:
        async with self._assignments_lock:
            return self._assignments.get(assignment_id)

    async def create_assignment(
        self, data: AssignmentCreate, idempotency_key: Optional[UUID] = None
    ) -> Assignment:
        if idempotency_key:
            cached = await self.get_idempotent_result(idempotency_key)
            if cached and isinstance(cached, Assignment):
                return cached

        async with self._assignments_lock:
            now = _now()
            assignment = Assignment(
                id=uuid4(),
                created_at=now,
                updated_at=now,
                **data.model_dump(),
            )
            self._assignments[assignment.id] = assignment

        if idempotency_key:
            await self.save_idempotent_result(idempotency_key, assignment)

        return assignment

    async def update_assignment(
        self, assignment_id: UUID, data: AssignmentUpdate
    ) -> Optional[Assignment]:
        async with self._assignments_lock:
            assignment = self._assignments.get(assignment_id)
            if assignment is None:
                return None

            updates = data.model_dump(exclude_unset=True)
            updated = assignment.model_copy(update={**updates, "updated_at": _now()})
            self._assignments[assignment_id] = updated
            return updated

    async def delete_assignment(self, assignment_id: UUID) -> bool:
        async with self._assignments_lock:
            return self._assignments.pop(assignment_id, None) is not None

    # ── Сдачи (Submissions) ──────────────────────────────────────────────

    async def create_submission(
        self, data: SubmissionCreate, idempotency_key: Optional[UUID] = None
    ) -> Submission:
        if idempotency_key:
            cached = await self.get_idempotent_result(idempotency_key)
            if cached and isinstance(cached, Submission):
                return cached

        async with self._submissions_lock:
            submission = Submission(
                id=uuid4(),
                submitted_at=_now(),
                status=SubmissionStatus.SUBMITTED,
                artifacts_url=None,
                review_id=None,
                **data.model_dump(),
            )
            self._submissions[submission.id] = submission

        if idempotency_key:
            await self.save_idempotent_result(idempotency_key, submission)

        return submission

    async def get_submission(self, submission_id: UUID) -> Optional[Submission]:
        async with self._submissions_lock:
            return self._submissions.get(submission_id)

    async def get_submission_artifacts(
        self, submission_id: UUID
    ) -> Optional[SubmissionArtifacts]:
        async with self._submissions_lock:
            sub = self._submissions.get(submission_id)
            if sub is None:
                return None
            return SubmissionArtifacts(artifacts_url=sub.artifacts_url)

    # ── Рецензии (Reviews) ───────────────────────────────────────────────

    async def get_submission_review(self, submission_id: UUID) -> Optional[Review]:
        async with self._reviews_lock:
            review_id = self._submission_reviews.get(submission_id)
            if review_id is None:
                return None
            return self._reviews.get(review_id)

    async def create_submission_review(
        self, submission_id: UUID, data: ReviewCreate
    ) -> Optional[Review]:
        async with self._submissions_lock:
            sub = self._submissions.get(submission_id)
            if sub is None:
                return None

        async with self._reviews_lock:
            now = _now()
            review = Review(
                id=uuid4(),
                created_at=now,
                updated_at=now,
                **data.model_dump(),
            )
            self._reviews[review.id] = review
            self._submission_reviews[submission_id] = review.id

        # Обновляем review_id в объекте submission
        async with self._submissions_lock:
            self._submissions[submission_id] = sub.model_copy(
                update={"review_id": review.id}
            )

        return review

    async def update_submission_review(
        self, submission_id: UUID, data: ReviewUpdate
    ) -> Optional[Review]:
        async with self._reviews_lock:
            review_id = self._submission_reviews.get(submission_id)
            if review_id is None:
                return None

            review = self._reviews.get(review_id)
            if review is None:
                return None

            updates = data.model_dump(exclude_unset=True)
            updated = review.model_copy(update={**updates, "updated_at": _now()})
            self._reviews[review_id] = updated
            return updated


# Глобальный синглтон хранилища
storage = Storage()
