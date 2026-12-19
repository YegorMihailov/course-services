import json
from datetime import date, datetime
from typing import List, Optional, Tuple
from uuid import UUID

from src.application.interfaces import CacheBackend
from src.domain.entities import AssignmentEntity, CourseEntity, CourseStatus

COURSES_LIST_VERSION_KEY = "courses:list:version"


def course_cache_key(course_id: UUID) -> str:
    return f"course:{course_id}"


def assignment_cache_key(assignment_id: UUID) -> str:
    return f"assignment:{assignment_id}"


def course_list_cache_key(version: int, limit: int, offset: int) -> str:
    return f"courses:list:v{version}:limit:{limit}:offset:{offset}"


def serialize_course(course: CourseEntity) -> str:
    return json.dumps(
        {
            "id": str(course.id),
            "title": course.title,
            "description": course.description,
            "teacher_id": str(course.teacher_id),
            "status": course.status.value,
            "created_at": course.created_at.isoformat(),
            "updated_at": course.updated_at.isoformat(),
            "version": course.version,
        }
    )


def deserialize_course(raw: str) -> CourseEntity:
    data = json.loads(raw)
    return CourseEntity(
        id=UUID(data["id"]),
        title=data["title"],
        description=data["description"],
        teacher_id=UUID(data["teacher_id"]),
        status=CourseStatus(data["status"]),
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        version=int(data.get("version", 1)),
    )


def serialize_course_list(courses: List[CourseEntity], total: int) -> str:
    return json.dumps(
        {
            "total": total,
            "items": [json.loads(serialize_course(c)) for c in courses],
        }
    )


def deserialize_course_list(raw: str) -> Tuple[List[CourseEntity], int]:
    data = json.loads(raw)
    items = [deserialize_course(json.dumps(item)) for item in data["items"]]
    return items, int(data["total"])


def serialize_assignment(assignment: AssignmentEntity) -> str:
    return json.dumps(
        {
            "id": str(assignment.id),
            "title": assignment.title,
            "description": assignment.description,
            "course_id": str(assignment.course_id),
            "attempts_limit": assignment.attempts_limit,
            "date_start": assignment.date_start.isoformat(),
            "date_end": assignment.date_end.isoformat(),
            "materials_url": assignment.materials_url,
            "created_at": assignment.created_at.isoformat(),
            "updated_at": assignment.updated_at.isoformat(),
            "version": assignment.version,
        }
    )


def deserialize_assignment(raw: str) -> AssignmentEntity:
    data = json.loads(raw)
    return AssignmentEntity(
        id=UUID(data["id"]),
        title=data["title"],
        description=data["description"],
        course_id=UUID(data["course_id"]),
        attempts_limit=int(data["attempts_limit"]),
        date_start=date.fromisoformat(data["date_start"]),
        date_end=date.fromisoformat(data["date_end"]),
        materials_url=data["materials_url"],
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        version=int(data.get("version", 1)),
    )


async def get_course_list_version(cache: Optional[CacheBackend]) -> int:
    if cache is None:
        return 0
    raw = await cache.get(COURSES_LIST_VERSION_KEY)
    return int(raw) if raw is not None else 0


async def invalidate_course_cache(
    cache: Optional[CacheBackend],
    course_id: Optional[UUID] = None,
) -> None:
    if cache is None:
        return
    if course_id is not None:
        await cache.delete(course_cache_key(course_id))
    await cache.incr(COURSES_LIST_VERSION_KEY)
