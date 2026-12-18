from typing import Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from src.application.use_cases import (
    CreateReviewCommand,
    CreateSubmissionCommand,
    CreateSubmissionReviewUseCase,
    CreateSubmissionUseCase,
    GetSubmissionArtifactsUseCase,
    GetSubmissionReviewUseCase,
    GetSubmissionUseCase,
    UpdateReviewCommand,
    UpdateSubmissionReviewUseCase,
)
from src.web.dependencies import (
    Role,
    TokenPayload,
    get_create_submission_use_case,
    get_current_user,
    require_roles,
    use_case_factory,
)
from src.web.schemas import (
    ErrorResponse,
    Review,
    ReviewCreate,
    ReviewUpdate,
    Submission,
    SubmissionArtifacts,
    SubmissionCreate,
)

submissions_router = APIRouter(prefix="/api/v1/submissions", tags=["Submissions"])


@submissions_router.post(
    "/",
    response_model=Submission,
    status_code=201,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
    },
    summary="Отправить решение на проверку",
    description="Доступно только студенту (Student)",
)
async def create_submission(
    body: SubmissionCreate,
    idempotency_key: UUID = Header(..., alias="Idempotency-Key"),
    user: TokenPayload = Depends(require_roles(Role.STUDENT)),
    use_case: CreateSubmissionUseCase = Depends(get_create_submission_use_case),
) -> Union[Submission, ErrorResponse]:
    submission = await use_case.execute(
        CreateSubmissionCommand(
            assignment_id=body.assignment_id,
            repository_url=str(body.repository_url),
            idempotency_key=idempotency_key,
        )
    )
    return Submission.model_validate(submission)


@submissions_router.get(
    "/{id}",
    response_model=Submission,
    responses={
        "401": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Получить информацию о сдаче",
)
async def get_submission(
    id: UUID,
    user: TokenPayload = Depends(get_current_user),
    use_case: GetSubmissionUseCase = Depends(use_case_factory(GetSubmissionUseCase)),
) -> Union[Submission, ErrorResponse]:
    submission = await use_case.execute(id)
    return Submission.model_validate(submission)


@submissions_router.get(
    "/{id}/artifacts",
    response_model=SubmissionArtifacts,
    responses={
        "401": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Получить артефакты сборки и логов тестирования",
)
async def get_submission_artifacts(
    id: UUID,
    user: TokenPayload = Depends(get_current_user),
    use_case: GetSubmissionArtifactsUseCase = Depends(
        use_case_factory(GetSubmissionArtifactsUseCase)
    ),
) -> Union[SubmissionArtifacts, ErrorResponse]:
    artifacts_url = await use_case.execute(id)
    return SubmissionArtifacts.model_validate({"artifacts_url": artifacts_url})


@submissions_router.get(
    "/{id}/review",
    response_model=Review,
    responses={
        "401": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Получить рецензию и оценку работы",
)
async def get_submission_review(
    id: UUID,
    user: TokenPayload = Depends(get_current_user),
    use_case: GetSubmissionReviewUseCase = Depends(
        use_case_factory(GetSubmissionReviewUseCase)
    ),
) -> Union[Review, ErrorResponse]:
    review = await use_case.execute(id)
    return Review.model_validate(review)


@submissions_router.post(
    "/{id}/review",
    response_model=Review,
    status_code=201,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Создать рецензию и выставить оценку",
    description="Доступно преподавателю после наступления дедлайна",
)
async def create_submission_review(
    id: UUID,
    body: ReviewCreate,
    user: TokenPayload = Depends(require_roles(Role.TEACHER)),
    use_case: CreateSubmissionReviewUseCase = Depends(
        use_case_factory(CreateSubmissionReviewUseCase)
    ),
) -> Union[Review, ErrorResponse]:
    review = await use_case.execute(
        CreateReviewCommand(
            submission_id=id,
            type=body.type,
            feedback=body.feedback,
            rank=body.rank,
            status=body.status,
        )
    )
    return Review.model_validate(review)


@submissions_router.patch(
    "/{id}/review",
    response_model=Review,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "403": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Частично изменить рецензию или оценку",
    description="Доступно преподавателю курса",
)
async def update_submission_review(
    id: UUID,
    body: ReviewUpdate,
    user: TokenPayload = Depends(require_roles(Role.TEACHER)),
    use_case: UpdateSubmissionReviewUseCase = Depends(
        use_case_factory(UpdateSubmissionReviewUseCase)
    ),
) -> Union[Review, ErrorResponse]:
    review = await use_case.execute(
        UpdateReviewCommand(
            submission_id=id,
            type=body.type,
            feedback=body.feedback,
            rank=body.rank,
            status=body.status,
        )
    )
    return Review.model_validate(review)
