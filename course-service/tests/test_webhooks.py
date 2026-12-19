import json
import time
import uuid

import pytest

from src.core.config import get_settings
from src.web.dependencies import sign_webhook_payload


def _create_submission(app_client, admin_headers, teacher_headers, student_headers):
    c_res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Course For Signed Webhooks",
            "description": "Course description exceeding thirty two characters.",
            "teacher_id": str(uuid.uuid4()),
            "status": "ACTIVE",
        },
    )
    course_id = c_res.json()["id"]

    a_res = app_client.post(
        "/api/v1/assignments/",
        headers={**teacher_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Webhook Lab Assignment",
            "description": "Submit repository and receive signed webhook",
            "course_id": course_id,
            "attempts_limit": 5,
            "date_start": "2026-09-01",
            "date_end": "2026-10-01",
            "materials_url": "https://example.com/materials",
        },
    )
    assignment_id = a_res.json()["id"]

    s_res = app_client.post(
        "/api/v1/submissions/",
        headers={**student_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "assignment_id": assignment_id,
            "repository_url": "https://github.com/student/webhook-lab",
        },
    )
    assert s_res.status_code == 201
    return s_res.json()["id"]


def _post_signed_webhook(app_client, payload: dict, *, timestamp: int | None = None):
    settings = get_settings()
    ts = int(time.time()) if timestamp is None else timestamp
    raw_body = json.dumps(payload).encode("utf-8")
    signature = sign_webhook_payload(settings.webhook.secret, ts, raw_body)
    return app_client.post(
        "/api/v1/webhooks/verification",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": signature,
            "X-Webhook-Timestamp": str(ts),
        },
    )


@pytest.mark.system
def test_signed_webhook_updates_submission_and_deduplicates_replay(
    app_client, admin_headers, teacher_headers, student_headers
):
    submission_id = _create_submission(
        app_client, admin_headers, teacher_headers, student_headers
    )
    event_id = str(uuid.uuid4())
    payload = {
        "event_id": event_id,
        "submission_id": submission_id,
        "status": "COMPLETED",
        "artifacts_url": "https://artifacts.example.com/build-42.zip",
        "score": 9.2,
        "feedback": "All integration tests passed",
    }

    res = _post_signed_webhook(app_client, payload)
    assert res.status_code == 200
    body = res.json()
    assert body["submission_id"] == submission_id
    assert body["status"] == "COMPLETED"
    assert body["duplicate"] is False

    res_dup = _post_signed_webhook(app_client, payload)
    assert res_dup.status_code == 200
    assert res_dup.json()["duplicate"] is True

    sub_res = app_client.get(
        f"/api/v1/submissions/{submission_id}", headers=student_headers
    )
    assert sub_res.status_code == 200
    assert sub_res.json()["status"] == "COMPLETED"
    assert (
        sub_res.json()["artifacts_url"]
        == "https://artifacts.example.com/build-42.zip"
    )
    assert sub_res.json()["review_id"] is not None

    rev_res = app_client.get(
        f"/api/v1/submissions/{submission_id}/review", headers=student_headers
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["type"] == "auto"
    assert rev_res.json()["rank"] == 9.2
    assert rev_res.json()["status"] == "PASSED"


@pytest.mark.integration
def test_webhook_rejects_missing_invalid_or_expired_signature(app_client):
    payload = {
        "event_id": str(uuid.uuid4()),
        "submission_id": str(uuid.uuid4()),
        "status": "COMPLETED",
    }

    res_no_headers = app_client.post("/api/v1/webhooks/verification", json=payload)
    assert res_no_headers.status_code == 401
    assert res_no_headers.headers.get("content-type") == "application/problem+json"

    res_bad_sig = app_client.post(
        "/api/v1/webhooks/verification",
        json=payload,
        headers={
            "X-Webhook-Signature": "sha256=deadbeef",
            "X-Webhook-Timestamp": str(int(time.time())),
        },
    )
    assert res_bad_sig.status_code == 401

    res_expired = _post_signed_webhook(
        app_client,
        payload,
        timestamp=int(time.time()) - 3600,
    )
    assert res_expired.status_code == 401


@pytest.mark.integration
def test_webhook_returns_404_for_missing_submission(app_client):
    payload = {
        "event_id": str(uuid.uuid4()),
        "submission_id": str(uuid.uuid4()),
        "status": "FAILED",
    }
    res = _post_signed_webhook(app_client, payload)
    assert res.status_code == 404
    assert res.headers.get("content-type") == "application/problem+json"
