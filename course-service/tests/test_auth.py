import base64
import json
import uuid

import jwt
import pytest

from src.core.config import get_settings

pytestmark = pytest.mark.integration


def _make_unsigned_jwt(payload: dict[str, str]) -> str:
    header = (
        base64.urlsafe_b64encode(
            json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    body = (
        base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8"))
        .rstrip(b"=")
        .decode("ascii")
    )
    return f"{header}.{body}."


def _make_wrong_secret_jwt() -> str:
    settings = get_settings()
    return jwt.encode(
        {"sub": str(uuid.uuid4()), "role": "Admin"},
        key="wrong-secret-key-with-at-least-32-bytes-length",
        algorithm=settings.security.jwt_algorithm,
    )


def _make_invalid_payload_jwt() -> str:
    settings = get_settings()
    return jwt.encode(
        {"sub": "not-a-uuid", "role": "Admin"},
        key=settings.security.jwt_secret,
        algorithm=settings.security.jwt_algorithm,
    )


@pytest.mark.parametrize(
    "token",
    [
        pytest.param("not-a-jwt-token", id="malformed"),
        pytest.param(
            _make_unsigned_jwt({"sub": str(uuid.uuid4()), "role": "Admin"}),
            id="unsigned-alg-none",
        ),
        pytest.param(_make_wrong_secret_jwt(), id="wrong-signature"),
        pytest.param(_make_invalid_payload_jwt(), id="invalid-payload"),
    ],
)
def test_rejects_invalid_or_unsigned_jwt(app_client, token):
    res = app_client.get(
        "/api/v1/courses",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 401
    assert res.headers.get("content-type") == "application/problem+json"
    assert "X-Request-ID" in res.headers
    body = res.json()
    assert body["status"] == 401
    assert body["code"] == "HTTPException"
    assert body["request_id"] == res.headers["X-Request-ID"]
