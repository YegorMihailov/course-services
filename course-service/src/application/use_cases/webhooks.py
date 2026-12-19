from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from src.application.interfaces import UnitOfWork
from src.domain.entities import (
    OutboxMessage,
    ReviewEntity,
    ReviewStatus,
    ReviewType,
    SubmissionStatus,
)
from src.domain.exceptions import BusinessRuleError, NotFoundError


@dataclass(frozen=True)
class HandleVerificationWebhookCommand:
    """Команда обработки webhook-уведомления от внешнего сервиса проверки"""

    event_id: UUID
    submission_id: UUID
    status: SubmissionStatus
    artifacts_url: Optional[str] = None
    score: Optional[float] = None
    feedback: Optional[str] = None


@dataclass(frozen=True)
class WebhookProcessResult:
    """Результат обработки webhook-события"""

    submission_id: UUID
    status: SubmissionStatus
    duplicate: bool = False


class HandleVerificationWebhookUseCase:
    """Use Case обработки подписанных webhook-событий с идемпотентностью"""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(
        self, cmd: HandleVerificationWebhookCommand
    ) -> WebhookProcessResult:
        idem_key = f"webhook:{cmd.event_id}"
        async with self._uow:
            existing = await self._uow.idempotency.get(idem_key)
            if existing is not None:
                return WebhookProcessResult(
                    submission_id=cmd.submission_id,
                    status=cmd.status,
                    duplicate=True,
                )

            submission = await self._uow.submissions.get(cmd.submission_id)
            if submission is None:
                raise NotFoundError(f"Submission {cmd.submission_id} not found")

            if cmd.status == SubmissionStatus.SUBMITTED:
                raise BusinessRuleError(
                    "Webhook status cannot revert submission to SUBMITTED"
                )

            submission.complete_verification(
                status=cmd.status,
                artifacts_url=cmd.artifacts_url,
            )

            if cmd.score is not None and submission.review_id is None:
                review_status = (
                    ReviewStatus.PASSED
                    if cmd.status == SubmissionStatus.COMPLETED
                    else ReviewStatus.FAILED
                )
                auto_review = ReviewEntity(
                    type=ReviewType.AUTO,
                    feedback=cmd.feedback or "Automated verification result",
                    rank=cmd.score,
                    status=review_status,
                )
                submission.attach_review(auto_review.id)
                await self._uow.reviews.create(submission.id, auto_review)

            await self._uow.submissions.update(submission)
            await self._uow.outbox.add(
                OutboxMessage(
                    event_type="submission.verification_completed",
                    payload={
                        "event_id": str(cmd.event_id),
                        "submission_id": str(submission.id),
                        "status": submission.status.value,
                    },
                )
            )
            await self._uow.idempotency.save(idem_key, submission.id)
            await self._uow.commit()

            return WebhookProcessResult(
                submission_id=submission.id,
                status=submission.status,
                duplicate=False,
            )
