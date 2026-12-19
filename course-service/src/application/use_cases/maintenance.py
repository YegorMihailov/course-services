from dataclasses import dataclass
from datetime import timedelta

from src.application.interfaces import UnitOfWork
from src.domain.entities import utc_now


@dataclass(frozen=True)
class CleanupResult:
    """Результат фоновой очистки устаревших записей"""

    deleted_outbox: int
    deleted_idempotency: int


class CleanupMaintenanceUseCase:
    """Фоновая задача обслуживания для удаления старых записей"""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def execute(self, retention_hours: int = 168) -> CleanupResult:
        """Удаляет обработанные сообщения outbox и старые ключи идемпотентности"""
        cutoff = utc_now() - timedelta(hours=max(0, retention_hours))
        async with self._uow:
            deleted_outbox = await self._uow.outbox.delete_processed_older_than(
                cutoff
            )
            deleted_idempotency = await self._uow.idempotency.delete_older_than(
                cutoff
            )
            await self._uow.commit()
        return CleanupResult(
            deleted_outbox=deleted_outbox,
            deleted_idempotency=deleted_idempotency,
        )
