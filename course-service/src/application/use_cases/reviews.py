from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from src.application.interfaces import UnitOfWork
from src.domain.entities import OutboxMessage, ReviewEntity, ReviewStatus, ReviewType
from src.domain.exceptions import NotFoundError


@dataclass(frozen=True)
class CreateReviewCommand:
    submission_id: UUID
    type: ReviewType
    feedback: str
    rank: float
    status: ReviewStatus


@dataclass(frozen=True)
class UpdateReviewCommand:
    submission_id: UUID
    type: Optional[ReviewType] = None
    feedback: Optional[str] = None
    rank: Optional[float] = None
    status: Optional[ReviewStatus] = None


class GetSubmissionReviewUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, submission_id: UUID) -> ReviewEntity:
        async with self._uow:
            review = await self._uow.reviews.get_by_submission(submission_id)
            if review is None:
                raise NotFoundError(f"Review for submission {submission_id} not found")
            return review


class CreateSubmissionReviewUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, cmd: CreateReviewCommand) -> ReviewEntity:
        async with self._uow:
            submission = await self._uow.submissions.get(cmd.submission_id)
            if submission is None:
                raise NotFoundError(f"Submission {cmd.submission_id} not found")

            review = ReviewEntity(
                type=cmd.type,
                feedback=cmd.feedback,
                rank=cmd.rank,
                status=cmd.status,
            )
            submission.attach_review(review.id)

            created = await self._uow.reviews.create(cmd.submission_id, review)
            await self._uow.submissions.update(submission)
            await self._uow.outbox.add(
                OutboxMessage(
                    event_type="review.created",
                    payload={
                        "submission_id": str(cmd.submission_id),
                        "review_id": str(created.id),
                        "status": created.status.value,
                    },
                )
            )
            await self._uow.commit()
            return created


class UpdateSubmissionReviewUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, cmd: UpdateReviewCommand) -> ReviewEntity:
        async with self._uow:
            review = await self._uow.reviews.get_by_submission(cmd.submission_id)
            if review is None:
                raise NotFoundError(
                    f"Review for submission {cmd.submission_id} not found"
                )

            review.apply_updates(
                type=cmd.type,
                feedback=cmd.feedback,
                rank=cmd.rank,
                status=cmd.status,
            )
            updated = await self._uow.reviews.update(cmd.submission_id, review)
            if updated is None:
                raise NotFoundError(
                    f"Review for submission {cmd.submission_id} not found"
                )
            await self._uow.commit()
            return updated
