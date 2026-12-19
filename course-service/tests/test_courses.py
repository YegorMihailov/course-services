import uuid

import pytest

pytestmark = pytest.mark.integration


def test_get_courses_unauthorized(app_client):
    res = app_client.get("/api/v1/courses")
    assert res.status_code == 401
    assert res.headers.get("content-type") == "application/problem+json"
    assert "X-Request-ID" in res.headers


def test_create_and_get_course(app_client, admin_headers):
    idempotency_key = str(uuid.uuid4())
    teacher_id = str(uuid.uuid4())
    payload = {
        "title": "Python Architecture Course",
        "description": "Comprehensive course on Python architecture and patterns.",
        "teacher_id": teacher_id,
        "status": "ACTIVE",
    }

    res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res.status_code == 201
    course_data = res.json()
    assert course_data["title"] == payload["title"]
    assert "id" in course_data
    course_id = course_data["id"]

    res_repeat = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": idempotency_key},
        json=payload,
    )
    assert res_repeat.status_code == 201
    assert res_repeat.json()["id"] == course_id

    res_get = app_client.get(f"/api/v1/courses/{course_id}", headers=admin_headers)
    assert res_get.status_code == 200
    assert res_get.json()["id"] == course_id

    res_list = app_client.get("/api/v1/courses", headers=admin_headers)
    assert res_list.status_code == 200
    list_data = res_list.json()
    assert list_data["pagination"]["total"] == 1
    assert len(list_data["data"]) == 1


def test_create_course_forbidden_for_student(app_client, student_headers):
    payload = {
        "title": "Unauthorized Course Creation",
        "description": "Student should not be able to create any courses at all.",
        "teacher_id": str(uuid.uuid4()),
        "status": "ACTIVE",
    }
    res = app_client.post(
        "/api/v1/courses",
        headers={**student_headers, "Idempotency-Key": str(uuid.uuid4())},
        json=payload,
    )
    assert res.status_code == 403
    assert res.headers.get("content-type") == "application/problem+json"


def test_update_course(app_client, admin_headers, teacher_headers, student_headers):
    create_res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Initial Course Title",
            "description": "Initial long description for this course instance.",
            "teacher_id": str(uuid.uuid4()),
            "status": "ACTIVE",
        },
    )
    course_id = create_res.json()["id"]

    patch_res = app_client.patch(
        f"/api/v1/courses/{course_id}",
        headers=teacher_headers,
        json={"title": "Updated Course Title By Teacher"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["title"] == "Updated Course Title By Teacher"

    student_res = app_client.patch(
        f"/api/v1/courses/{course_id}",
        headers=student_headers,
        json={"title": "Hacked Title By Student"},
    )
    assert student_res.status_code == 403

    missing_res = app_client.patch(
        f"/api/v1/courses/{uuid.uuid4()}",
        headers=admin_headers,
        json={"title": "Non-existent course title"},
    )
    assert missing_res.status_code == 404


def test_delete_course(app_client, admin_headers, teacher_headers):
    create_res = app_client.post(
        "/api/v1/courses",
        headers={**admin_headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": "Course to be deleted soon",
            "description": "This course is created specifically for the deletion test.",
            "teacher_id": str(uuid.uuid4()),
            "status": "DRAFT",
        },
    )
    course_id = create_res.json()["id"]

    res_teacher = app_client.delete(
        f"/api/v1/courses/{course_id}", headers=teacher_headers
    )
    assert res_teacher.status_code == 403

    res_admin = app_client.delete(f"/api/v1/courses/{course_id}", headers=admin_headers)
    assert res_admin.status_code == 200

    res_again = app_client.delete(f"/api/v1/courses/{course_id}", headers=admin_headers)
    assert res_again.status_code == 404
