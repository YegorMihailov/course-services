from dataclasses import dataclass
from typing import List, Optional, Tuple
from uuid import UUID

from src.application.interfaces import CacheBackend, UnitOfWork
from src.application.use_cases.cache_helpers import (
    course_cache_key,
    course_list_cache_key,
    deserialize_course,
    deserialize_course_list,
    get_course_list_version,
    invalidate_course_cache,
    serialize_course,
    serialize_course_list,
)
from src.domain.entities import CourseEntity, CourseStatus
from src.domain.exceptions import NotFoundError


@dataclass(frozen=True)
class ListCoursesQuery:
    limit: int = 10
    offset: int = 0


@dataclass(frozen=True)
class CreateCourseCommand:
    title: str
    description: str
    teacher_id: UUID
    status: CourseStatus
    idempotency_key: UUID


@dataclass(frozen=True)
class UpdateCourseCommand:
    course_id: UUID
    title: Optional[str] = None
    description: Optional[str] = None
    teacher_id: Optional[UUID] = None
    status: Optional[CourseStatus] = None


class ListCoursesUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
        cache_ttl_seconds: int = 60,
    ) -> None:
        self._uow = uow
        self._cache = cache
        self._cache_ttl_seconds = cache_ttl_seconds

    async def execute(self, query: ListCoursesQuery) -> Tuple[List[CourseEntity], int]:
        version = await get_course_list_version(self._cache)
        cache_key = course_list_cache_key(version, query.limit, query.offset)
        if self._cache is not None:
            cached = await self._cache.get(cache_key)
            if cached is not None:
                return deserialize_course_list(cached)

        async with self._uow:
            courses, total = await self._uow.courses.list(
                limit=query.limit, offset=query.offset
            )

        if self._cache is not None:
            await self._cache.set(
                cache_key,
                serialize_course_list(courses, total),
                self._cache_ttl_seconds,
            )
        return courses, total


class GetCourseUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
        cache_ttl_seconds: int = 120,
    ) -> None:
        self._uow = uow
        self._cache = cache
        self._cache_ttl_seconds = cache_ttl_seconds

    async def execute(self, course_id: UUID) -> CourseEntity:
        cache_key = course_cache_key(course_id)
        if self._cache is not None:
            cached = await self._cache.get(cache_key)
            if cached is not None:
                return deserialize_course(cached)

        async with self._uow:
            course = await self._uow.courses.get(course_id)
            if course is None:
                raise NotFoundError(f"Course {course_id} not found")

        if self._cache is not None:
            await self._cache.set(
                cache_key, serialize_course(course), self._cache_ttl_seconds
            )
        return course


class CreateCourseUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
    ) -> None:
        self._uow = uow
        self._cache = cache

    async def execute(self, cmd: CreateCourseCommand) -> CourseEntity:
        idem_key = f"course:{cmd.idempotency_key}"
        async with self._uow:
            cached = await self._uow.idempotency.get(idem_key)
            if isinstance(cached, CourseEntity):
                return cached

            course = CourseEntity(
                title=cmd.title,
                description=cmd.description,
                teacher_id=cmd.teacher_id,
                status=cmd.status,
            )
            created = await self._uow.courses.create(course)
            await self._uow.idempotency.save(idem_key, created)
            await self._uow.commit()

        await invalidate_course_cache(self._cache)
        return created


class UpdateCourseUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
    ) -> None:
        self._uow = uow
        self._cache = cache

    async def execute(self, cmd: UpdateCourseCommand) -> CourseEntity:
        async with self._uow:
            course = await self._uow.courses.get(cmd.course_id)
            if course is None:
                raise NotFoundError(f"Course {cmd.course_id} not found")

            course.apply_updates(
                title=cmd.title,
                description=cmd.description,
                teacher_id=cmd.teacher_id,
                status=cmd.status,
            )
            updated = await self._uow.courses.update(course)
            if updated is None:
                raise NotFoundError(f"Course {cmd.course_id} not found")
            await self._uow.commit()

        await invalidate_course_cache(self._cache, cmd.course_id)
        return updated


class DeleteCourseUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        cache: Optional[CacheBackend] = None,
    ) -> None:
        self._uow = uow
        self._cache = cache

    async def execute(self, course_id: UUID) -> None:
        async with self._uow:
            deleted = await self._uow.courses.delete(course_id)
            if not deleted:
                raise NotFoundError(f"Course {course_id} not found")
            await self._uow.commit()

        await invalidate_course_cache(self._cache, course_id)
