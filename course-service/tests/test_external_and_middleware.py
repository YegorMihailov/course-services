import asyncio
import uuid

import pytest

from src.core.external import (
    call_external_verification_service,
    get_external_semaphore,
)


@pytest.mark.integration
def test_custom_request_id_preserved(app_client):
    custom_rid = str(uuid.uuid4())
    res = app_client.get("/service", headers={"X-Request-ID": custom_rid})
    assert res.status_code == 200
    assert res.headers.get("X-Request-ID") == custom_rid


@pytest.mark.integration
def test_validation_error_format(app_client, admin_headers):
    res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={"title": "Too short"},
    )
    assert res.status_code == 400
    assert res.headers.get("content-type") == "application/problem+json"
    body = res.json()
    assert body["code"] == "ValidationError"
    assert "request_id" in body


@pytest.mark.unit
@pytest.mark.asyncio
async def test_external_service_concurrency_and_semaphore():
    semaphore = get_external_semaphore()
    assert semaphore is not None

    tasks = [
        call_external_verification_service({"id": str(uuid.uuid4())}) for _ in range(3)
    ]
    results = await asyncio.gather(*tasks)
    assert len(results) == 3
    for r in results:
        assert r["status"] == "PROCESSING"
        assert r["processed"] is True
