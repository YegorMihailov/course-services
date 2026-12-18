import functools
from enum import Enum
from typing import Callable, TypeVar
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.application.interfaces import UnitOfWork, VerificationGateway
from src.application.use_cases import (
    CreateSubmissionUseCase,
    ProcessOutboxUseCase,
)
from src.core.config import get_settings
from src.infrastructure import (
    ExternalVerificationAdapter,
    SqlAlchemyUnitOfWork,
    build_engine,
    build_session_factory,
)

security = HTTPBearer(auto_error=False)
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
    """Фабрика зависимостей для проверки ролей"""

    def role_checker(user: TokenPayload = Depends(get_current_user)) -> TokenPayload:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=403, detail="Недостаточно прав для выполнения операции"
            )
        return user

    return role_checker


@functools.lru_cache
def get_db_engine() -> AsyncEngine:
    """Создаёт и кэширует асинхронный движок базы данных"""
    return build_engine(get_settings())


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Возвращает фабрику сессий SQLAlchemy"""
    return build_session_factory(get_db_engine())


def get_uow(
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> UnitOfWork:
    """Фабрика Unit of Work"""
    return SqlAlchemyUnitOfWork(session_factory)


def get_verification_gateway() -> VerificationGateway:
    """Фабрика адаптера внешнего сервиса проверки"""
    return ExternalVerificationAdapter()


def use_case_factory(
    use_case_cls: Callable[[UnitOfWork], TUseCase],
) -> Callable[[UnitOfWork], TUseCase]:
    """Фабрика для внедрения Use Case через FastAPI Depends"""

    def _build(uow: UnitOfWork = Depends(get_uow)) -> TUseCase:
        return use_case_cls(uow)

    return _build


def get_create_submission_use_case(
    uow: UnitOfWork = Depends(get_uow),
    gateway: VerificationGateway = Depends(get_verification_gateway),
) -> CreateSubmissionUseCase:
    """Фабрика CreateSubmissionUseCase с обработчиком Transactional Outbox"""
    outbox_processor = ProcessOutboxUseCase(uow=uow, verification_gateway=gateway)
    return CreateSubmissionUseCase(uow=uow, outbox_processor=outbox_processor)
