import logging
from uuid import UUID

from src.application.interfaces import UnitOfWork, VerificationGateway
from src.domain.entities import OutboxMessage

logger = logging.getLogger(__name__)


class ProcessOutboxUseCase:
    """Обработчик сообщений Transactional Outbox"""

    def __init__(
        self,
        uow: UnitOfWork,
        verification_gateway: VerificationGateway,
    ) -> None:
        self._uow = uow
        self._verification_gateway = verification_gateway

    async def execute(self, limit: int = 100) -> int:
        """Отправляет накопленные события outbox и обновляет их статус"""
        async with self._uow:
            pending = await self._uow.outbox.list_pending(limit=limit)
        return await self._process_batch(pending)

    async def _process_batch(self, messages: list[OutboxMessage]) -> int:
        if not messages:
            return 0

        processed_count = 0
        for message in messages:
            await self._dispatch_message(message)
            processed_count += 1
        return processed_count

    async def _dispatch_message(self, message: OutboxMessage) -> None:
        submission_id_raw = message.payload.get("submission_id")
        repository_url = str(message.payload.get("repository_url", ""))

        try:
            if (
                message.event_type == "submission.created"
                and submission_id_raw is not None
            ):
                submission_id = UUID(str(submission_id_raw))
                result = await self._verification_gateway.verify_submission(
                    submission_id=submission_id,
                    repository_url=repository_url,
                )
                async with self._uow:
                    submission = await self._uow.submissions.get(submission_id)
                    if submission is not None:
                        if result.get("status") == "FAILED":
                            submission.mark_failed()
                        else:
                            submission.mark_processing()
                        await self._uow.submissions.update(submission)
                    message.mark_processed()
                    await self._uow.outbox.update(message)
                    await self._uow.commit()
                return

            async with self._uow:
                message.mark_processed()
                await self._uow.outbox.update(message)
                await self._uow.commit()
        except Exception as exc:
            logger.exception("Failed to process outbox message %s", message.id)
            async with self._uow:
                message.mark_failed(str(exc))
                await self._uow.outbox.update(message)
                await self._uow.commit()


class RetryFailedOutboxUseCase(ProcessOutboxUseCase):
    """Фоновая задача повторной отправки сбойных сообщений outbox"""

    async def execute(self, limit: int = 100) -> int:
        """Повторно обрабатывает сообщения outbox со статусом FAILED"""
        async with self._uow:
            failed = await self._uow.outbox.list_failed(limit=limit)
        return await self._process_batch(failed)
