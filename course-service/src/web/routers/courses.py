from typing import Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response

from src.application.use_cases import (
    CreateCourseCommand,
    CreateCourseUseCase,
    DeleteCourseUseCase,
    GetCourseUseCase,
    ListCoursesQuery,
    ListCoursesUseCase,
    UpdateCourseCommand,
    UpdateCourseUseCase,
)
from src.web.dependencies import (
    Role,
    TokenPayload,
    get_course_use_case,
    get_create_course_use_case,
    get_current_user,
    get_delete_course_use_case,
    get_list_courses_use_case,
    get_update_course_use_case,
    require_roles,
)
from src.web.schemas import (
    Course,
    CourseCreate,
    CourseList,
    CourseUpdate,
    ErrorResponse,
    Pagination,
)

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
    use_case: ListCoursesUseCase = Depends(get_list_courses_use_case),
) -> Union[CourseList, ErrorResponse]:
    courses, total = await use_case.execute(
        ListCoursesQuery(limit=limit, offset=offset)
    )
    return CourseList(
        data=[Course.model_validate(c) for c in courses],
        pagination=Pagination(offset=offset, limit=limit, total=total),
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
    use_case: CreateCourseUseCase = Depends(get_create_course_use_case),
) -> Union[Course, ErrorResponse]:
    course = await use_case.execute(
        CreateCourseCommand(
            title=body.title,
            description=body.description,
            teacher_id=body.teacher_id,
            status=body.status,
            idempotency_key=idempotency_key,
        )
    )
    return Course.model_validate(course)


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
    use_case: GetCourseUseCase = Depends(get_course_use_case),
) -> Union[Course, ErrorResponse]:
    course = await use_case.execute(id)
    return Course.model_validate(course)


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
    use_case: UpdateCourseUseCase = Depends(get_update_course_use_case),
) -> Union[Course, ErrorResponse]:
    course = await use_case.execute(
        UpdateCourseCommand(
            course_id=id,
            title=body.title,
            description=body.description,
            teacher_id=body.teacher_id,
            status=body.status,
        )
    )
    return Course.model_validate(course)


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
    use_case: DeleteCourseUseCase = Depends(get_delete_course_use_case),
) -> Response:
    await use_case.execute(id)
    return Response(status_code=200)
