from abc import ABC, abstractmethod
from datetime import datetime
from types import TracebackType
from typing import Any, List, Optional, Protocol, Tuple
from uuid import UUID

from src.domain.entities import (
    AssignmentEntity,
    CourseEntity,
    OutboxMessage,
    ReviewEntity,
    SubmissionEntity,
)


class CourseRepository(ABC):
    """Абстрактный репозиторий курсов"""

    @abstractmethod
    async def list(
        self, limit: int = 10, offset: int = 0
    ) -> Tuple[List[CourseEntity], int]:
        """Возвращает срез курсов и общее количество"""

    @abstractmethod
    async def get(self, course_id: UUID) -> Optional[CourseEntity]:
        """Возвращает курс по идентификатору"""

    @abstractmethod
    async def create(self, course: CourseEntity) -> CourseEntity:
        """Сохраняет новый курс"""

    @abstractmethod
    async def update(self, course: CourseEntity) -> Optional[CourseEntity]:
        """Обновляет существующий курс"""

    @abstractmethod
    async def delete(self, course_id: UUID) -> bool:
        """Удаляет курс по идентификатору"""


class AssignmentRepository(ABC):
    """Абстрактный репозиторий заданий"""

    @abstractmethod
    async def list(
        self,
        limit: int = 10,
        offset: int = 0,
        course_id: Optional[UUID] = None,
    ) -> List[AssignmentEntity]:
        """Возвращает список заданий с опциональным фильтром по курсу"""

    @abstractmethod
    async def get(self, assignment_id: UUID) -> Optional[AssignmentEntity]:
        """Возвращает задание по идентификатору"""

    @abstractmethod
    async def create(self, assignment: AssignmentEntity) -> AssignmentEntity:
        """Сохраняет новое задание"""

    @abstractmethod
    async def update(self, assignment: AssignmentEntity) -> Optional[AssignmentEntity]:
        """Обновляет существующее задание"""

    @abstractmethod
    async def delete(self, assignment_id: UUID) -> bool:
        """Удаляет задание по идентификатору"""


class SubmissionRepository(ABC):
    """Абстрактный репозиторий сдач решений"""

    @abstractmethod
    async def create(self, submission: SubmissionEntity) -> SubmissionEntity:
        """Сохраняет новую сдачу"""

    @abstractmethod
    async def get(self, submission_id: UUID) -> Optional[SubmissionEntity]:
        """Возвращает сдачу по идентификатору"""

    @abstractmethod
    async def update(self, submission: SubmissionEntity) -> Optional[SubmissionEntity]:
        """Обновляет существующую сдачу"""


class ReviewRepository(ABC):
    """Абстрактный репозиторий рецензий"""

    @abstractmethod
    async def get_by_submission(self, submission_id: UUID) -> Optional[ReviewEntity]:
        """Возвращает рецензию для сдачи"""

    @abstractmethod
    async def create(
        self, submission_id: UUID, review: ReviewEntity
    ) -> ReviewEntity:
        """Сохраняет рецензию и связывает её со сдачей"""

    @abstractmethod
    async def update(
        self, submission_id: UUID, review: ReviewEntity
    ) -> Optional[ReviewEntity]:
        """Обновляет существующую рецензию для сдачи"""


class IdempotencyRepository(ABC):
    """Абстрактный репозиторий ключей идемпотентности"""

    @abstractmethod
    async def get(self, key: str) -> Optional[Any]:
        """Возвращает сохранённый результат по ключу идемпотентности"""

    @abstractmethod
    async def save(self, key: str, value: Any) -> None:
        """Сохраняет результат по ключу идемпотентности"""

    @abstractmethod
    async def delete_older_than(self, cutoff: datetime) -> int:
        """Удаляет устаревшие ключи идемпотентности"""


class OutboxRepository(ABC):
    """Абстрактный репозиторий сообщений Transactional Outbox"""

    @abstractmethod
    async def add(self, message: OutboxMessage) -> OutboxMessage:
        """Добавляет событие в таблицу outbox в рамках текущей транзакции"""

    @abstractmethod
    async def list_pending(self, limit: int = 100) -> List[OutboxMessage]:
        """Возвращает необработанные сообщения outbox"""

    @abstractmethod
    async def list_failed(self, limit: int = 100) -> List[OutboxMessage]:
        """Возвращает сообщения outbox со статусом FAILED"""

    @abstractmethod
    async def update(self, message: OutboxMessage) -> None:
        """Обновляет состояние сообщения outbox"""

    @abstractmethod
    async def delete_processed_older_than(self, cutoff: datetime) -> int:
        """Удаляет старые обработанные сообщения outbox"""


class UnitOfWork(ABC):
    """Паттерн Unit of Work — единая граница транзакции"""

    courses: CourseRepository
    assignments: AssignmentRepository
    submissions: SubmissionRepository
    reviews: ReviewRepository
    idempotency: IdempotencyRepository
    outbox: OutboxRepository

    @abstractmethod
    async def __aenter__(self) -> "UnitOfWork":
        """Открывает границу транзакции"""

    @abstractmethod
    async def __aexit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Закрывает транзакцию"""

    @abstractmethod
    async def commit(self) -> None:
        """Фиксирует изменения транзакции"""

    @abstractmethod
    async def rollback(self) -> None:
        """Откатывает изменения транзакции"""


class VerificationGateway(Protocol):
    """Порт для взаимодействия с внешним сервисом проверки"""

    async def verify_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        """Отправляет решение во внешний сервис проверки"""


class PlagiarismGateway(Protocol):
    """Порт для взаимодействия с сервисом проверки заимствований"""

    async def check_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        """Отправляет решение на проверку заимствований"""


class CacheBackend(ABC):
    """Абстрактный адаптер кэша для паттерна Cache Aside"""

    @abstractmethod
    async def get(self, key: str) -> Optional[str]:
        """Возвращает значение из кэша по ключу"""

    @abstractmethod
    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        """Сохраняет значение в кэше с заданным TTL"""

    @abstractmethod
    async def delete(self, *keys: str) -> None:
        """Удаляет указанные ключи из кэша"""

    @abstractmethod
    async def incr(self, key: str) -> int:
        """Увеличивает числовой счётчик в кэше и возвращает новое значение"""


class RateLimiter(Protocol):
    """Порт ограничителя частоты запросов"""

    async def check_rate_limit(
        self, key: str, limit: int, window_seconds: int
    ) -> tuple[bool, int]:
        """Проверяет лимит запросов и возвращает флаг доступа и Retry-After"""
