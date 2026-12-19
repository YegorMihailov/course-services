import uuid

import pytest


@pytest.mark.system
def test_submissions_full_lifecycle(
    app_client, admin_headers, teacher_headers, student_headers
):
    c_res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Course for Submissions Lifecycle",
            "description": "Parent course used for testing student submissions.",
            "teacher_id": str(uuid.uuid4()),
            "status": "ACTIVE",
        },
    )
    course_id = c_res.json()["id"]

    a_res = app_client.post(
        "/api/v1/assignments/",
        headers={**teacher_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Lab 1 Submission Target",
            "description": "Students should submit repo url for this lab.",
            "course_id": course_id,
            "attempts_limit": 5,
            "date_start": "2026-09-01",
            "date_end": "2026-10-01",
            "materials_url": "https://example.com/materials",
        },
    )
    assignment_id = a_res.json()["id"]

    res_teacher_submit = app_client.post(
        "/api/v1/submissions/",
        headers={**teacher_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "assignment_id": assignment_id,
            "repository_url": "https://github.com/student/lab1",
        },
    )
    assert res_teacher_submit.status_code == 403

    idempotency_key = str(uuid.uuid4())
    sub_payload = {
        "assignment_id": assignment_id,
        "repository_url": "https://github.com/student/lab1",
    }
    res_sub = app_client.post(
        "/api/v1/submissions/",
        headers={**student_headers, "Idempotency-Key": idempotency_key},
        json=sub_payload,
    )
    assert res_sub.status_code == 201
    submission = res_sub.json()
    submission_id = submission["id"]
    assert submission["status"] == "SUBMITTED"

    res_repeat = app_client.post(
        "/api/v1/submissions/",
        headers={**student_headers, "Idempotency-Key": idempotency_key},
        json=sub_payload,
    )
    assert res_repeat.status_code == 201
    assert res_repeat.json()["id"] == submission_id

    res_get = app_client.get(
        f"/api/v1/submissions/{submission_id}", headers=student_headers
    )
    assert res_get.status_code == 200
    assert res_get.json()["id"] == submission_id

    res_art = app_client.get(
        f"/api/v1/submissions/{submission_id}/artifacts",
        headers=student_headers,
    )
    assert res_art.status_code == 200

    res_rev_missing = app_client.get(
        f"/api/v1/submissions/{submission_id}/review", headers=teacher_headers
    )
    assert res_rev_missing.status_code == 404

    review_payload = {
        "type": "manual",
        "feedback": "Great work on this laboratory assignment!",
        "rank": 9.5,
        "status": "PASSED",
    }
    res_rev_student = app_client.post(
        f"/api/v1/submissions/{submission_id}/review",
        headers=student_headers,
        json=review_payload,
    )
    assert res_rev_student.status_code == 403

    res_rev_create = app_client.post(
        f"/api/v1/submissions/{submission_id}/review",
        headers=teacher_headers,
        json=review_payload,
    )
    assert res_rev_create.status_code == 201
    review = res_rev_create.json()
    assert review["rank"] == 9.5
    assert review["status"] == "PASSED"

    res_rev_get = app_client.get(
        f"/api/v1/submissions/{submission_id}/review", headers=student_headers
    )
    assert res_rev_get.status_code == 200
    assert res_rev_get.json()["feedback"] == review_payload["feedback"]

    res_rev_patch = app_client.patch(
        f"/api/v1/submissions/{submission_id}/review",
        headers=teacher_headers,
        json={"rank": 10.0, "feedback": "Updated: Perfect work!"},
    )
    assert res_rev_patch.status_code == 200
    assert res_rev_patch.json()["rank"] == 10.0


@pytest.mark.integration
def test_submission_invalid_assignment(app_client, student_headers):
    res = app_client.post(
        "/api/v1/submissions/",
        headers={**student_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "assignment_id": str(uuid.uuid4()),
            "repository_url": "https://github.com/student/repo",
        },
    )
    assert res.status_code == 400
    assert res.headers.get("content-type") == "application/problem+json"
