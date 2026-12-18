from enum import Enum
from typing import Callable, TypeVar
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from src.application.interfaces import UnitOfWork, VerificationGateway
from src.application.use_cases import (
    CreateSubmissionUseCase,
    ProcessOutboxUseCase,
)
from src.core.config import get_settings
from src.infrastructure import (
    ExternalVerificationAdapter,
    InMemoryStore,
    InMemoryUnitOfWork,
)

security = HTTPBearer(auto_error=False)
_default_store = InMemoryStore()
TUseCase = TypeVar("TUseCase")


class Role(str, Enum):
    ADMIN = "Admin"
    TEACHER = "Teacher"
    STUDENT = "Student"


class TokenPayload(BaseModel):
    sub: UUID
    role: Role


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> TokenPayload:
    if not credentials:
        raise HTTPException(status_code=401, detail="Отсутствует заголовок авторизации")

    token = credentials.credentials
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            key=settings.security.jwt_secret,
            algorithms=[settings.security.jwt_algorithm],
        )
        return TokenPayload(sub=UUID(payload["sub"]), role=Role(payload["role"]))
    except jwt.PyJWTError as e:
        raise HTTPException(status_code=401, detail=f"Недействительный токен: {str(e)}")
    except (KeyError, ValueError):
        raise HTTPException(
            status_code=401, detail="Неверная структура полезной нагрузки токена"
        )


def require_roles(*allowed_roles: Role):
    """Фабрика зависимостей для проверки ролей."""

    def role_checker(user: TokenPayload = Depends(get_current_user)) -> TokenPayload:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=403, detail="Недостаточно прав для выполнения операции"
            )
        return user

    return role_checker


def get_store() -> InMemoryStore:
    """Возвращает хранилище по умолчанию (переопределяется в тестах через DI)."""
    return _default_store


def get_uow(store: InMemoryStore = Depends(get_store)) -> UnitOfWork:
    """Фабрика Unit of Work (Facade)."""
    return InMemoryUnitOfWork(store)


def get_verification_gateway() -> VerificationGateway:
    """Фабрика адаптера внешнего сервиса проверки."""
    return ExternalVerificationAdapter()


def use_case_factory(
    use_case_cls: Callable[[UnitOfWork], TUseCase],
) -> Callable[[UnitOfWork], TUseCase]:
    """Фабрика (Factory Method) для внедрения Use Case через FastAPI Depends."""

    def _build(uow: UnitOfWork = Depends(get_uow)) -> TUseCase:
        return use_case_cls(uow)

    return _build


def get_create_submission_use_case(
    uow: UnitOfWork = Depends(get_uow),
    gateway: VerificationGateway = Depends(get_verification_gateway),
) -> CreateSubmissionUseCase:
    """Фабрика CreateSubmissionUseCase с обработчиком Transactional Outbox."""
    outbox_processor = ProcessOutboxUseCase(uow=uow, verification_gateway=gateway)
    return CreateSubmissionUseCase(uow=uow, outbox_processor=outbox_processor)
