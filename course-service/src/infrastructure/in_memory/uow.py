from types import TracebackType
from typing import Optional

from src.application.interfaces import UnitOfWork
from src.infrastructure.in_memory.repositories import (
    InMemoryAssignmentRepository,
    InMemoryCourseRepository,
    InMemoryIdempotencyRepository,
    InMemoryOutboxRepository,
    InMemoryReviewRepository,
    InMemorySubmissionRepository,
)
from src.infrastructure.in_memory.state import InMemoryState, InMemoryStore


class InMemoryUnitOfWork(UnitOfWork):
    """In-memory реализация Unit of Work с поддержкой отката транзакции."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store
        self._tx_state: Optional[InMemoryState] = None
        self._committed = False

    async def __aenter__(self) -> "InMemoryUnitOfWork":
        await self._store.lock.acquire()
        self._tx_state = self._store.state.clone()
        self._committed = False

        self.courses = InMemoryCourseRepository(self._tx_state)
        self.assignments = InMemoryAssignmentRepository(self._tx_state)
        self.submissions = InMemorySubmissionRepository(self._tx_state)
        self.reviews = InMemoryReviewRepository(self._tx_state)
        self.idempotency = InMemoryIdempotencyRepository(self._tx_state)
        self.outbox = InMemoryOutboxRepository(self._tx_state)
        return self

    async def __aexit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        try:
            if exc_type is not None or not self._committed:
                await self.rollback()
        finally:
            self._tx_state = None
            if self._store.lock.locked():
                self._store.lock.release()

    async def commit(self) -> None:
        if self._tx_state is not None:
            self._store.state = self._tx_state
            self._committed = True

    async def rollback(self) -> None:
        self._tx_state = None
        self._committed = False
