import asyncio
import copy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from src.domain.entities import (
    AssignmentEntity,
    CourseEntity,
    OutboxMessage,
    ReviewEntity,
    SubmissionEntity,
)


@dataclass
class InMemoryState:
    """Снимок состояния in-memory хранилища для изоляции транзакции"""

    courses: dict[UUID, CourseEntity] = field(default_factory=dict)
    assignments: dict[UUID, AssignmentEntity] = field(default_factory=dict)
    submissions: dict[UUID, SubmissionEntity] = field(default_factory=dict)
    reviews: dict[UUID, ReviewEntity] = field(default_factory=dict)
    submission_reviews: dict[UUID, UUID] = field(default_factory=dict)
    idempotency: dict[str, Any] = field(default_factory=dict)
    idempotency_created_at: dict[str, datetime] = field(default_factory=dict)
    outbox: dict[UUID, OutboxMessage] = field(default_factory=dict)

    def clone(self) -> "InMemoryState":
        return copy.deepcopy(self)


class InMemoryStore:
    """In-memory хранилище с примитивом синхронизации"""

    def __init__(self) -> None:
        self.state = InMemoryState()
        self.lock = asyncio.Lock()

    def clear(self) -> None:
        self.state = InMemoryState()
