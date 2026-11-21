from enum import Enum
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from src.core.config import get_settings

security = HTTPBearer(auto_error=False)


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
            options={"verify_signature": False},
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
