from typing import Union

from fastapi import APIRouter, Depends

from src.application.use_cases import (
    HandleVerificationWebhookCommand,
    HandleVerificationWebhookUseCase,
)
from src.web.dependencies import use_case_factory, verify_webhook_signature
from src.web.schemas import (
    ErrorResponse,
    VerificationWebhookPayload,
    WebhookAckResponse,
)

webhooks_router = APIRouter(prefix="/api/v1/webhooks", tags=["Webhooks"])


@webhooks_router.post(
    "/verification",
    response_model=WebhookAckResponse,
    status_code=200,
    responses={
        "400": {"model": ErrorResponse},
        "401": {"model": ErrorResponse},
        "404": {"model": ErrorResponse},
    },
    summary="Принять подписанное уведомление о проверке решения",
)
async def receive_verification_webhook(
    body: VerificationWebhookPayload,
    _: None = Depends(verify_webhook_signature),
    use_case: HandleVerificationWebhookUseCase = Depends(
        use_case_factory(HandleVerificationWebhookUseCase)
    ),
) -> Union[WebhookAckResponse, ErrorResponse]:
    result = await use_case.execute(
        HandleVerificationWebhookCommand(
            event_id=body.event_id,
            submission_id=body.submission_id,
            status=body.status,
            artifacts_url=(
                str(body.artifacts_url) if body.artifacts_url is not None else None
            ),
            score=body.score,
            feedback=body.feedback,
        )
    )
    return WebhookAckResponse.model_validate(result)
