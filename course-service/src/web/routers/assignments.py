import logging
from typing import List, Optional, Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from src.core.storage import storage
from src.web.dependencies import Role, TokenPayload, get_current_user, require_roles
from src.web.schemas import (
    Assignment,
    AssignmentCreate,
    AssignmentUpdate,
    ErrorResponse,
)

logger = logging.getLogger(__name__)

assignments_router = APIRouter(prefix="/api/v1/assignments", tags=["Assignments"])


@assignments_router.get(
    "/",
    response_model=List[Assignment],
    responses={"401": {"model": ErrorResponse}},
    summary="Получить список заданий",
)
async def get_assignments(
    limit: int = Query(default=10, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    course_id: Optional[UUID] = None,
    user: TokenPayload = Depends(get_current_user),
) -> Union[List[Assignment], ErrorResponse]:
    assignments = await storage.list_assignments(
        limit=limit or 10, offset=offset or 0, course_id=course_id
    )
    return assignments


@assignments_router.post(
    "/",
    response_model=Assignment,
    status_code=201,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
    },
    summary="Создать новое задание",
    description="Доступно администратору и преподавателю",
)
async def create_assignment(
    body: AssignmentCreate,
    idempotency_key: UUID = Header(..., alias="Idempotency-Key"),
    user: TokenPayload = Depends(require_roles(Role.ADMIN, Role.TEACHER)),
) -> Union[Assignment, ErrorResponse]:
    course = await storage.get_course(body.course_id)
    if course is None:
        raise HTTPException(
            status_code=400,
            detail=f"Course {body.course_id} does not exist",
        )

    assignment = await storage.create_assignment(body, idempotency_key=idempotency_key)
    return assignment


@assignments_router.get(
    "/{id}",
    response_model=Assignment,
    responses={
        "401": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Получить условие задания",
)
async def get_assignment(
    id: UUID,
    user: TokenPayload = Depends(get_current_user),
) -> Union[Assignment, ErrorResponse]:
    assignment = await storage.get_assignment(id)
    if assignment is None:
        raise HTTPException(status_code=404, detail=f"Assignment {id} not found")
    return assignment


@assignments_router.patch(
    "/{id}",
    response_model=Assignment,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Частично обновить задание",
    description="Доступно администратору и преподавателю курса",
)
async def update_assignment(
    id: UUID,
    body: AssignmentUpdate,
    user: TokenPayload = Depends(require_roles(Role.ADMIN, Role.TEACHER)),
) -> Union[Assignment, ErrorResponse]:
    if body.course_id is not None:
        course = await storage.get_course(body.course_id)
        if course is None:
            raise HTTPException(
                status_code=400,
                detail=f"Course {body.course_id} does not exist",
            )

    assignment = await storage.update_assignment(id, body)
    if assignment is None:
        raise HTTPException(status_code=404, detail=f"Assignment {id} not found")
    return assignment


@assignments_router.delete(
    "/{id}",
    status_code=200,
    responses={
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Удалить задание",
    description="Доступно администратору и преподавателю",
)
async def delete_assignment(
    id: UUID,
    user: TokenPayload = Depends(require_roles(Role.ADMIN, Role.TEACHER)),
) -> Response:
    deleted = await storage.delete_assignment(id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Assignment {id} not found")
    return Response(status_code=200)
