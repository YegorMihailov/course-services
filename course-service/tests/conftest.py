import asyncio
import uuid
from pathlib import Path
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.config import get_settings
from src.infrastructure.cache import InMemoryCacheAdapter, InMemoryRateLimiter
from src.infrastructure.db import Base
from src.web.app import create_app
from src.web.dependencies import (
    get_cache_backend,
    get_rate_limiter,
    get_session_factory,
    get_verification_gateway,
)
from src.web.routers import (
    assignments_router,
    courses_router,
    service_router,
    submissions_router,
    webhooks_router,
)


class _StubVerificationGateway:
    """Быстрая заглушка шлюза проверки для стандартных API-тестов"""

    async def verify_submission(
        self, submission_id: uuid.UUID, repository_url: str
    ) -> dict[str, Any]:
        return {"status": "PROCESSING", "processed": True}


async def _create_schema(db_url: str) -> None:
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def app(settings, tmp_path: Path):
    db_file = tmp_path / "test_course_service.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    asyncio.run(_create_schema(db_url))

    engine = create_async_engine(db_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    fastapi_app = create_app(
        settings,
        (
            service_router,
            courses_router,
            assignments_router,
            submissions_router,
            webhooks_router,
        ),
    )
    cache = InMemoryCacheAdapter()
    limiter = InMemoryRateLimiter()
    fastapi_app.dependency_overrides[get_session_factory] = lambda: session_factory
    fastapi_app.dependency_overrides[get_cache_backend] = lambda: cache
    fastapi_app.dependency_overrides[get_rate_limiter] = lambda: limiter
    fastapi_app.dependency_overrides[get_verification_gateway] = (
        lambda: _StubVerificationGateway()
    )
    yield fastapi_app
    asyncio.run(engine.dispose())


@pytest.fixture
def app_client(app):
    return TestClient(app)


def make_token(role: str, sub: str | None = None) -> str:
    """Генерация JWT-токена с заданной ролью"""
    settings = get_settings()
    payload = {
        "sub": sub or str(uuid.uuid4()),
        "role": role,
    }
    return jwt.encode(
        payload,
        key=settings.security.jwt_secret,
        algorithm=settings.security.jwt_algorithm,
    )


@pytest.fixture
def admin_headers():
    return {"Authorization": f"Bearer {make_token('Admin')}"}


@pytest.fixture
def teacher_headers():
    return {"Authorization": f"Bearer {make_token('Teacher')}"}


@pytest.fixture
def student_headers():
    return {"Authorization": f"Bearer {make_token('Student')}"}
