from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.domain.entities import (
    CourseStatus,
    ReviewStatus,
    ReviewType,
    SubmissionStatus,
)
from src.infrastructure.db import (
    AssignmentModel,
    Base,
    CourseModel,
    ReviewModel,
    SubmissionModel,
)

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_orm_schema_and_relationships_with_async_attrs():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        table_names = await conn.run_sync(
            lambda sync_conn: set(inspect(sync_conn).get_table_names())
        )

    assert table_names == {
        "courses",
        "assignments",
        "submissions",
        "reviews",
        "outbox_messages",
        "idempotency_keys",
    }

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        course = CourseModel(
            title="ORM and Async SQLAlchemy",
            description="Course description with at least thirty two characters.",
            teacher_id=uuid4(),
            status=CourseStatus.ACTIVE,
        )
        assignment = AssignmentModel(
            course=course,
            title="Lab 5",
            description="Implement ORM models",
            attempts_limit=5,
            date_start=date(2026, 9, 1),
            date_end=date(2026, 10, 1),
            materials_url="https://example.com/lab5",
        )
        session.add_all([course, assignment])
        await session.flush()

        submission = SubmissionModel(
            assignment_id=assignment.id,
            repository_url="https://github.com/student/lab5",
            status=SubmissionStatus.SUBMITTED,
        )
        session.add(submission)
        await session.flush()

        review = ReviewModel(
            submission_id=submission.id,
            type=ReviewType.MANUAL,
            feedback="Clean ORM models!",
            rank=9.5,
            status=ReviewStatus.PASSED,
        )
        session.add(review)
        await session.commit()

    async with session_factory() as session:
        loaded_course = await session.get(CourseModel, course.id)
        assert loaded_course is not None
        loaded_assignments = await loaded_course.awaitable_attrs.assignments
        assert len(loaded_assignments) == 1
        assert loaded_assignments[0].title == "Lab 5"

        loaded_submission = await session.get(SubmissionModel, submission.id)
        assert loaded_submission is not None
        loaded_review = await loaded_submission.awaitable_attrs.review
        assert loaded_review is not None
        assert loaded_review.rank == 9.5

    await engine.dispose()
