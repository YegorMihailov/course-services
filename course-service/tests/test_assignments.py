import uuid

import pytest

pytestmark = pytest.mark.integration


def test_create_and_get_assignment(app_client, admin_headers, teacher_headers):
    course_res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Course for Assignment Testing",
            "description": "Parent course for testing assignments relationships.",
            "teacher_id": str(uuid.uuid4()),
            "status": "ACTIVE",
        },
    )
    course_id = course_res.json()["id"]

    idempotency_key = str(uuid.uuid4())
    payload = {
        "title": "Assignment 1: Algorithms",
        "description": "Implement basic sorting algorithms in Python.",
        "course_id": course_id,
        "attempts_limit": 5,
        "date_start": "2026-09-01",
        "date_end": "2026-10-01",
        "materials_url": "https://example.com/materials/lab1",
    }

    res = app_client.post(
        "/api/v1/assignments/",
        headers={**teacher_headers, "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res.status_code == 201
    assignment = res.json()
    assert assignment["title"] == payload["title"]
    assignment_id = assignment["id"]

    res_repeat = app_client.post(
        "/api/v1/assignments/",
        headers={**teacher_headers, "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res_repeat.status_code == 201
    assert res_repeat.json()["id"] == assignment_id

    res_get = app_client.get(
        f"/api/v1/assignments/{assignment_id}", headers=teacher_headers
    )
    assert res_get.status_code == 200
    assert res_get.json()["id"] == assignment_id

    res_list = app_client.get(
        f"/api/v1/assignments/?course_id={course_id}", headers=teacher_headers
    )
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1


def test_create_assignment_invalid_course(app_client, teacher_headers):
    res = app_client.post(
        "/api/v1/assignments/",
        headers={**teacher_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Assignment for Missing Course",
            "description": "This assignment refers to a non-existent course ID.",
            "course_id": str(uuid.uuid4()),
            "attempts_limit": 3,
            "date_start": "2026-09-01",
            "date_end": "2026-10-01",
            "materials_url": "https://example.com/lab",
        },
    )
    assert res.status_code == 400
    assert res.headers.get("content-type") == "application/problem+json"


def test_update_and_delete_assignment(
    app_client, admin_headers, teacher_headers, student_headers
):
    c_res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Parent Course for Update Test",
            "description": "Parent course description for assignment testing.",
            "teacher_id": str(uuid.uuid4()),
            "status": "ACTIVE",
        },
    )
    course_id = c_res.json()["id"]

    a_res = app_client.post(
        "/api/v1/assignments/",
        headers={**teacher_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Initial Assignment Title",
            "description": "Description to be updated later in the test.",
            "course_id": course_id,
            "attempts_limit": 4,
            "date_start": "2026-09-01",
            "date_end": "2026-10-01",
            "materials_url": "https://example.com/materials",
        },
    )
    assignment_id = a_res.json()["id"]

    res_student = app_client.patch(
        f"/api/v1/assignments/{assignment_id}",
        headers=student_headers,
        json={"title": "Hacked Title"},
    )
    assert res_student.status_code == 403

    res_patch = app_client.patch(
        f"/api/v1/assignments/{assignment_id}",
        headers=teacher_headers,
        json={"title": "Updated Assignment Title"},
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["title"] == "Updated Assignment Title"

    res_del = app_client.delete(
        f"/api/v1/assignments/{assignment_id}", headers=teacher_headers
    )
    assert res_del.status_code == 200

    res_del_again = app_client.delete(
        f"/api/v1/assignments/{assignment_id}", headers=teacher_headers
    )
    assert res_del_again.status_code == 404
