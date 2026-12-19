from dataclasses import dataclass
from datetime import date
from typing import List, Optional
from uuid import UUID

from src.application.interfaces import CacheBackend, UnitOfWork
from src.application.use_cases.cache_helpers import (
    assignment_cache_key,
    deserialize_assignment,
    serialize_assignment,
)
from src.domain.entities import AssignmentEntity
from src.domain.exceptions import BusinessRuleError, NotFoundError


@dataclass(frozen=True)
class ListAssignmentsQuery:
    limit: int = 10
    offset: int = 0
    course_id: Optional[UUID] = None


@dataclass(frozen=True)
class CreateAssignmentCommand:
    title: str
    description: str
    course_id: UUID
    attempts_limit: int
    date_start: date
    date_end: date
    materials_url: str
    idempotency_key: UUID


@dataclass(frozen=True)
class UpdateAssignmentCommand:
    assignment_id: UUID
    title: Optional[str] = None
    description: Optional[str] = None
    course_id: Optional[UUID] = None
    attempts_limit: Optional[int] = None
    date_start: Optional[date] = None
    date_end: Optional[date] = None
    materials_url: Optional[str] = None


class ListAssignmentsUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, query: ListAssignmentsQuery) -> List[AssignmentEntity]:
        async with self._uow:
            return await self._uow.assignments.list(
                limit=query.limit,
                offset=query.offset,
                course_id=query.course_id,
            )


class GetAssignmentUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
        cache_ttl_seconds: int = 120,
    ) -> None:
        self._uow = uow
        self._cache = cache
        self._cache_ttl_seconds = cache_ttl_seconds

    async def execute(self, assignment_id: UUID) -> AssignmentEntity:
        cache_key = assignment_cache_key(assignment_id)
        if self._cache is not None:
            cached = await self._cache.get(cache_key)
            if cached is not None:
                return deserialize_assignment(cached)

        async with self._uow:
            assignment = await self._uow.assignments.get(assignment_id)
            if assignment is None:
                raise NotFoundError(f"Assignment {assignment_id} not found")

        if self._cache is not None:
            await self._cache.set(
                cache_key,
                serialize_assignment(assignment),
                self._cache_ttl_seconds,
            )
        return assignment


class CreateAssignmentUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, cmd: CreateAssignmentCommand) -> AssignmentEntity:
        idem_key = f"assignment:{cmd.idempotency_key}"
        async with self._uow:
            cached = await self._uow.idempotency.get(idem_key)
            if isinstance(cached, AssignmentEntity):
                return cached

            course = await self._uow.courses.get(cmd.course_id)
            if course is None:
                raise BusinessRuleError(f"Course {cmd.course_id} does not exist")

            assignment = AssignmentEntity(
                title=cmd.title,
                description=cmd.description,
                course_id=cmd.course_id,
                attempts_limit=cmd.attempts_limit,
                date_start=cmd.date_start,
                date_end=cmd.date_end,
                materials_url=cmd.materials_url,
            )
            created = await self._uow.assignments.create(assignment)
            await self._uow.idempotency.save(idem_key, created)
            await self._uow.commit()
            return created


class UpdateAssignmentUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
    ) -> None:
        self._uow = uow
        self._cache = cache

    async def execute(self, cmd: UpdateAssignmentCommand) -> AssignmentEntity:
        async with self._uow:
            if cmd.course_id is not None:
                course = await self._uow.courses.get(cmd.course_id)
                if course is None:
                    raise BusinessRuleError(f"Course {cmd.course_id} does not exist")

            assignment = await self._uow.assignments.get(cmd.assignment_id)
            if assignment is None:
                raise NotFoundError(f"Assignment {cmd.assignment_id} not found")

            assignment.apply_updates(
                title=cmd.title,
                description=cmd.description,
                course_id=cmd.course_id,
                attempts_limit=cmd.attempts_limit,
                date_start=cmd.date_start,
                date_end=cmd.date_end,
                materials_url=cmd.materials_url,
            )
            updated = await self._uow.assignments.update(assignment)
            if updated is None:
                raise NotFoundError(f"Assignment {cmd.assignment_id} not found")
            await self._uow.commit()

        if self._cache is not None:
            await self._cache.delete(assignment_cache_key(cmd.assignment_id))
        return updated


class DeleteAssignmentUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
    ) -> None:
        self._uow = uow
        self._cache = cache

    async def execute(self, assignment_id: UUID) -> None:
        async with self._uow:
            deleted = await self._uow.assignments.delete(assignment_id)
            if not deleted:
                raise NotFoundError(f"Assignment {assignment_id} not found")
            await self._uow.commit()

        if self._cache is not None:
            await self._cache.delete(assignment_cache_key(assignment_id))
