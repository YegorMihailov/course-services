from typing import Any
from uuid import UUID

from src.application.interfaces import PlagiarismGateway, UnitOfWork
from src.domain.entities import OutboxMessage
from src.domain.exceptions import NotFoundError


class CheckSubmissionPlagiarismUseCase:
    """Фоновая задача проверки сдачи на заимствования"""

    def __init__(
        self,
        uow: UnitOfWork,
        plagiarism_gateway: PlagiarismGateway,
    ) -> None:
        self._uow = uow
        self._plagiarism_gateway = plagiarism_gateway

    async def execute(self, submission_id: UUID) -> dict[str, Any]:
        """Отправляет решение на проверку заимствований с защитой от повторов"""
        idem_key = f"plagiarism:{submission_id}"
        async with self._uow:
            already_checked = await self._uow.idempotency.get(idem_key)
            if already_checked is not None:
                return {"status": "ALREADY_CHECKED", "duplicate": True}

            submission = await self._uow.submissions.get(submission_id)
            if submission is None:
                raise NotFoundError(f"Submission {submission_id} not found")

        result = await self._plagiarism_gateway.check_submission(
            submission_id=submission.id,
            repository_url=submission.repository_url,
        )

        async with self._uow:
            await self._uow.outbox.add(
                OutboxMessage(
                    event_type="submission.plagiarism_checked",
                    payload={
                        "submission_id": str(submission.id),
                        "status": result.get("status"),
                        "similarity": result.get("similarity"),
                        "degraded": result.get("degraded", False),
                    },
                )
            )
            if not result.get("degraded", False):
                await self._uow.idempotency.save(idem_key, submission.id)
            await self._uow.commit()

        return result
