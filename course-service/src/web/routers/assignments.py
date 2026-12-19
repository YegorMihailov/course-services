from typing import List, Optional, Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response

from src.application.use_cases import (
    CreateAssignmentCommand,
    CreateAssignmentUseCase,
    DeleteAssignmentUseCase,
    GetAssignmentUseCase,
    ListAssignmentsQuery,
    ListAssignmentsUseCase,
    UpdateAssignmentCommand,
    UpdateAssignmentUseCase,
)
from src.web.dependencies import (
    Role,
    TokenPayload,
    get_assignment_use_case,
    get_current_user,
    get_delete_assignment_use_case,
    get_update_assignment_use_case,
    require_roles,
    use_case_factory,
)
from src.web.schemas import (
    Assignment,
    AssignmentCreate,
    AssignmentUpdate,
    ErrorResponse,
)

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
    use_case: ListAssignmentsUseCase = Depends(
        use_case_factory(ListAssignmentsUseCase)
    ),
) -> Union[List[Assignment], ErrorResponse]:
    assignments = await use_case.execute(
        ListAssignmentsQuery(limit=limit, offset=offset, course_id=course_id)
    )
    return [Assignment.model_validate(a) for a in assignments]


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
    use_case: CreateAssignmentUseCase = Depends(
        use_case_factory(CreateAssignmentUseCase)
    ),
) -> Union[Assignment, ErrorResponse]:
    assignment = await use_case.execute(
        CreateAssignmentCommand(
            title=body.title,
            description=body.description,
            course_id=body.course_id,
            attempts_limit=body.attempts_limit,
            date_start=body.date_start,
            date_end=body.date_end,
            materials_url=str(body.materials_url),
            idempotency_key=idempotency_key,
        )
    )
    return Assignment.model_validate(assignment)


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
    use_case: GetAssignmentUseCase = Depends(get_assignment_use_case),
) -> Union[Assignment, ErrorResponse]:
    assignment = await use_case.execute(id)
    return Assignment.model_validate(assignment)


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
    use_case: UpdateAssignmentUseCase = Depends(get_update_assignment_use_case),
) -> Union[Assignment, ErrorResponse]:
    assignment = await use_case.execute(
        UpdateAssignmentCommand(
            assignment_id=id,
            title=body.title,
            description=body.description,
            course_id=body.course_id,
            attempts_limit=body.attempts_limit,
            date_start=body.date_start,
            date_end=body.date_end,
            materials_url=(
                str(body.materials_url) if body.materials_url is not None else None
            ),
        )
    )
    return Assignment.model_validate(assignment)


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
    use_case: DeleteAssignmentUseCase = Depends(get_delete_assignment_use_case),
) -> Response:
    await use_case.execute(id)
    return Response(status_code=200)
