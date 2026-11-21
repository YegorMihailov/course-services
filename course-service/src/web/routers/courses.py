import logging
from typing import Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from src.core.storage import storage
from src.web.dependencies import Role, TokenPayload, get_current_user, require_roles
from src.web.schemas import (
    Course,
    CourseCreate,
    CourseList,
    CourseUpdate,
    ErrorResponse,
    Pagination,
)

logger = logging.getLogger(__name__)

courses_router = APIRouter(prefix="/api/v1/courses", tags=["Courses"])


@courses_router.get(
    "",
    response_model=CourseList,
    responses={"401": {"model": ErrorResponse}},
    summary="Получить список доступных курсов",
)
async def get_courses(
    limit: int = Query(default=10, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: TokenPayload = Depends(get_current_user),
) -> Union[CourseList, ErrorResponse]:
    courses, total = await storage.list_courses(limit=limit or 10, offset=offset or 0)
    return CourseList(
        data=courses,
        pagination=Pagination(offset=offset or 0, limit=limit or 10, total=total),
    )


@courses_router.post(
    "",
    response_model=Course,
    status_code=201,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
    },
    summary="Создать новый курс",
    description="Доступно только администратору (Admin)",
)
async def create_course(
    body: CourseCreate,
    idempotency_key: UUID = Header(..., alias="Idempotency-Key"),
    user: TokenPayload = Depends(require_roles(Role.ADMIN)),
) -> Union[Course, ErrorResponse]:
    course = await storage.create_course(body, idempotency_key=idempotency_key)
    return course


@courses_router.get(
    "/{id}",
    response_model=Course,
    responses={
        "401": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Получить информацию о курсе",
)
async def get_course(
    id: UUID,
    user: TokenPayload = Depends(get_current_user),
) -> Union[Course, ErrorResponse]:
    course = await storage.get_course(id)
    if course is None:
        raise HTTPException(status_code=404, detail=f"Course {id} not found")
    return course


@courses_router.patch(
    "/{id}",
    response_model=Course,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Частично обновить данные курса",
    description="Доступно администратору и закрепленному преподавателю",
)
async def update_course(
    id: UUID,
    body: CourseUpdate,
    user: TokenPayload = Depends(require_roles(Role.ADMIN, Role.TEACHER)),
) -> Union[Course, ErrorResponse]:
    course = await storage.update_course(id, body)
    if course is None:
        raise HTTPException(status_code=404, detail=f"Course {id} not found")
    return course


@courses_router.delete(
    "/{id}",
    status_code=200,
    responses={
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Удалить курс",
    description="Доступно только администратору",
)
async def delete_course(
    id: UUID,
    user: TokenPayload = Depends(require_roles(Role.ADMIN)),
) -> Response:
    deleted = await storage.delete_course(id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Course {id} not found")
    return Response(status_code=200)
