import logging
from typing import Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException

from src.core.external import call_external_verification_service
from src.core.storage import storage
from src.web.dependencies import Role, TokenPayload, get_current_user, require_roles
from src.web.schemas import (
    ErrorResponse,
    Review,
    ReviewCreate,
    ReviewUpdate,
    Submission,
    SubmissionArtifacts,
    SubmissionCreate,
)

logger = logging.getLogger(__name__)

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
) -> Union[Submission, ErrorResponse]:
    assignment = await storage.get_assignment(body.assignment_id)
    if assignment is None:
        raise HTTPException(
            status_code=400,
            detail=f"Assignment {body.assignment_id} does not exist",
        )

    submission = await storage.create_submission(body, idempotency_key=idempotency_key)

    await call_external_verification_service(
        {"id": str(submission.id), "repository_url": str(body.repository_url)}
    )

    return submission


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
) -> Union[Submission, ErrorResponse]:
    submission = await storage.get_submission(id)
    if submission is None:
        raise HTTPException(status_code=404, detail=f"Submission {id} not found")
    return submission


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
) -> Union[SubmissionArtifacts, ErrorResponse]:
    artifacts = await storage.get_submission_artifacts(id)
    if artifacts is None:
        raise HTTPException(status_code=404, detail=f"Submission {id} not found")
    return artifacts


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
) -> Union[Review, ErrorResponse]:
    review = await storage.get_submission_review(id)
    if review is None:
        raise HTTPException(
            status_code=404,
            detail=f"Review for submission {id} not found",
        )
    return review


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
) -> Union[Review, ErrorResponse]:
    submission = await storage.get_submission(id)
    if submission is None:
        raise HTTPException(status_code=404, detail=f"Submission {id} not found")

    review = await storage.create_submission_review(id, body)
    if review is None:
        raise HTTPException(status_code=404, detail=f"Submission {id} not found")
    return review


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
) -> Union[Review, ErrorResponse]:
    review = await storage.update_submission_review(id, body)
    if review is None:
        raise HTTPException(
            status_code=404,
            detail=f"Review for submission {id} not found",
        )
    return review
