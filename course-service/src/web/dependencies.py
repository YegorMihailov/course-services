import functools
import hashlib
import hmac
import time
from enum import Enum
from typing import Callable, Optional, TypeVar
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.application.interfaces import (
    PlagiarismGateway,
    UnitOfWork,
    VerificationGateway,
)
from src.application.use_cases import (
    CreateSubmissionUseCase,
    ProcessOutboxUseCase,
)
from src.core.config import get_settings
from src.domain.exceptions import UnauthorizedError
from src.infrastructure import (
    ExternalPlagiarismAdapter,
    ExternalVerificationAdapter,
    ResilientHttpxClient,
    SqlAlchemyUnitOfWork,
    build_engine,
    build_plagiarism_http_client,
    build_session_factory,
    build_verification_http_client,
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


def sign_webhook_payload(secret: str, timestamp: int, body: bytes) -> str:
    """Формирует HMAC-SHA256 подпись для тела webhook-запроса"""
    signed_data = f"{timestamp}.".encode("utf-8") + body
    digest = hmac.new(
        secret.encode("utf-8"), signed_data, hashlib.sha256
    ).hexdigest()
    return f"sha256={digest}"


async def verify_webhook_signature(
    request: Request,
    x_webhook_signature: Optional[str] = Header(
        default=None, alias="X-Webhook-Signature"
    ),
    x_webhook_timestamp: Optional[str] = Header(
        default=None, alias="X-Webhook-Timestamp"
    ),
) -> None:
    """Проверяет HMAC-подпись и свежесть временной метки входящего webhook"""
    if not x_webhook_signature or not x_webhook_timestamp:
        raise UnauthorizedError("Missing webhook signature headers")

    try:
        timestamp = int(x_webhook_timestamp)
    except ValueError as exc:
        raise UnauthorizedError("Invalid webhook timestamp header") from exc

    settings = get_settings()
    if abs(int(time.time()) - timestamp) > settings.webhook.max_timestamp_skew_seconds:
        raise UnauthorizedError("Webhook timestamp is expired")

    raw_body = await request.body()
    expected = sign_webhook_payload(settings.webhook.secret, timestamp, raw_body)
    provided = x_webhook_signature.strip()
    if not provided.startswith("sha256="):
        provided = f"sha256={provided}"

    if not hmac.compare_digest(expected, provided):
        raise UnauthorizedError("Invalid webhook HMAC signature")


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


@functools.lru_cache
def get_verification_http_client() -> ResilientHttpxClient:
    """Создаёт и кэширует HTTP-клиент для сервиса проверки"""
    return build_verification_http_client(get_settings().external)


@functools.lru_cache
def get_plagiarism_http_client() -> ResilientHttpxClient:
    """Создаёт и кэширует HTTP-клиент для сервиса заимствований"""
    return build_plagiarism_http_client(get_settings().plagiarism)


def get_verification_gateway() -> VerificationGateway:
    """Фабрика ACL-адаптера внешнего сервиса проверки"""
    return ExternalVerificationAdapter(get_verification_http_client())


def get_plagiarism_gateway() -> PlagiarismGateway:
    """Фабрика ACL-адаптера сервиса проверки заимствований"""
    return ExternalPlagiarismAdapter(get_plagiarism_http_client())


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
