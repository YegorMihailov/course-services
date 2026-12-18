from types import TracebackType
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from src.application.interfaces import UnitOfWork
from src.domain.exceptions import BusinessRuleError, ConflictError
from src.infrastructure.db.repositories import (
    SqlAlchemyAssignmentRepository,
    SqlAlchemyCourseRepository,
    SqlAlchemyIdempotencyRepository,
    SqlAlchemyOutboxRepository,
    SqlAlchemyReviewRepository,
    SqlAlchemySubmissionRepository,
)


class SqlAlchemyUnitOfWork(UnitOfWork):
    """Асинхронный Unit of Work на базе SQLAlchemy AsyncSession"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: Optional[AsyncSession] = None
        self._committed = False

    async def __aenter__(self) -> "SqlAlchemyUnitOfWork":
        self._session = self._session_factory()
        self._committed = False

        self.courses = SqlAlchemyCourseRepository(self._session)
        self.assignments = SqlAlchemyAssignmentRepository(self._session)
        self.submissions = SqlAlchemySubmissionRepository(self._session)
        self.reviews = SqlAlchemyReviewRepository(self._session)
        self.idempotency = SqlAlchemyIdempotencyRepository(self._session)
        self.outbox = SqlAlchemyOutboxRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None or not self._committed:
                await self.rollback()
        finally:
            await self._session.close()
            self._session = None

    async def commit(self) -> None:
        if self._session is None:
            return
        try:
            await self._session.commit()
            self._committed = True
        except StaleDataError as exc:
            await self.rollback()
            raise ConflictError("Concurrent modification conflict") from exc
        except IntegrityError as exc:
            await self.rollback()
            raise BusinessRuleError("Database integrity constraint violated") from exc

    async def rollback(self) -> None:
        if self._session is not None:
            await self._session.rollback()
        self._committed = False
