import uuid

import jwt
import pytest
from fastapi.testclient import TestClient

from src.core.config import get_settings
from src.core.storage import storage
from src.web.app import create_app
from src.web.routers import (
    assignments_router,
    courses_router,
    service_router,
    submissions_router,
)


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def app(settings):
    return create_app(
        settings,
        (service_router, courses_router, assignments_router, submissions_router),
    )


@pytest.fixture
def app_client(app):
    return TestClient(app)


def make_token(role: str, sub: str | None = None) -> str:
    """Генерация JWT-токена с заданной ролью."""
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


@pytest.fixture(autouse=True)
def clean_storage():
    """Очистка in-memory хранилища перед каждым тестом."""
    storage._courses.clear()
    storage._assignments.clear()
    storage._submissions.clear()
    storage._reviews.clear()
    storage._submission_reviews.clear()
    storage._idempotency.clear()
    yield
