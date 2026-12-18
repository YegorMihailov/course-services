from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from src.application.interfaces import UnitOfWork
from src.application.use_cases.outbox import ProcessOutboxUseCase
from src.domain.entities import OutboxMessage, SubmissionEntity
from src.domain.exceptions import BusinessRuleError, NotFoundError


@dataclass(frozen=True)
class CreateSubmissionCommand:
    assignment_id: UUID
    repository_url: str
    idempotency_key: UUID


class CreateSubmissionUseCase:
    def __init__(
        self,
        uow: UnitOfWork,
        outbox_processor: Optional[ProcessOutboxUseCase] = None,
    ) -> None:
        self._uow = uow
        self._outbox_processor = outbox_processor

    async def execute(self, cmd: CreateSubmissionCommand) -> SubmissionEntity:
        idem_key = f"submission:{cmd.idempotency_key}"
        async with self._uow:
            cached = await self._uow.idempotency.get(idem_key)
            if isinstance(cached, SubmissionEntity):
                return cached

            assignment = await self._uow.assignments.get(cmd.assignment_id)
            if assignment is None:
                raise BusinessRuleError(
                    f"Assignment {cmd.assignment_id} does not exist"
                )

            submission = SubmissionEntity(
                assignment_id=cmd.assignment_id,
                repository_url=cmd.repository_url,
            )
            created = await self._uow.submissions.create(submission)

            # Атомарная запись события в Outbox в рамках той же транзакции UoW
            outbox_message = OutboxMessage(
                event_type="submission.created",
                payload={
                    "submission_id": str(created.id),
                    "assignment_id": str(created.assignment_id),
                    "repository_url": created.repository_url,
                },
            )
            await self._uow.outbox.add(outbox_message)
            await self._uow.idempotency.save(idem_key, created)
            await self._uow.commit()

        if self._outbox_processor is not None:
            await self._outbox_processor.execute()

        return created


class GetSubmissionUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, submission_id: UUID) -> SubmissionEntity:
        async with self._uow:
            submission = await self._uow.submissions.get(submission_id)
            if submission is None:
                raise NotFoundError(f"Submission {submission_id} not found")
            return submission


class GetSubmissionArtifactsUseCase:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, submission_id: UUID) -> Optional[str]:
        async with self._uow:
            submission = await self._uow.submissions.get(submission_id)
            if submission is None:
                raise NotFoundError(f"Submission {submission_id} not found")
            return submission.artifacts_url
