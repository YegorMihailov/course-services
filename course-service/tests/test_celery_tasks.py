import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.domain.entities import OutboxMessage, OutboxStatus, utc_now
from src.infrastructure.db import Base, SqlAlchemyUnitOfWork
from src.infrastructure.tasks import (
    celery_app,
    check_submission_plagiarism_task,
    cleanup_expired_records_task,
    process_outbox_task,
    retry_failed_outbox_task,
)
from src.infrastructure.tasks import tasks as tasks_module


@pytest.fixture(autouse=True)
def _force_eager_celery(monkeypatch):
    monkeypatch.setattr(celery_app.conf, "task_always_eager", True)
    monkeypatch.setattr(celery_app.conf, "task_eager_propagates", True)


@pytest.mark.unit
def test_celery_app_config_and_task_annotations():
    assert celery_app.conf.task_always_eager is True
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.task_reject_on_worker_lost is True
    assert celery_app.conf.task_serializer == "json"

    routes = celery_app.conf.task_routes
    assert routes["course_service.process_outbox"]["queue"] == "outbox"
    assert routes["course_service.retry_failed_outbox"]["queue"] == "outbox"
    assert routes["course_service.check_submission_plagiarism"]["queue"] == "plagiarism"
    assert routes["course_service.cleanup_expired_records"]["queue"] == "maintenance"

    schedule = celery_app.conf.beat_schedule
    assert "process-outbox-every-10s" in schedule
    assert "retry-failed-outbox-every-5m" in schedule
    assert "cleanup-expired-records-daily" in schedule

    assert process_outbox_task.max_retries == 3
    assert process_outbox_task.retry_backoff == 10
    assert process_outbox_task.retry_jitter is True
    assert process_outbox_task.soft_time_limit == 30
    assert process_outbox_task.time_limit == 60

    assert check_submission_plagiarism_task.max_retries == 2
    assert ValueError in check_submission_plagiarism_task.dont_autoretry_for
    assert check_submission_plagiarism_task.retry_backoff == 30

    assert retry_failed_outbox_task.max_retries == 2
    assert retry_failed_outbox_task.retry_backoff == 60

    assert cleanup_expired_records_task.max_retries == 1
    assert cleanup_expired_records_task.default_retry_delay == 300


@pytest.mark.unit
def test_process_outbox_task_eager(monkeypatch):
    mock_runner = AsyncMock(return_value=4)
    monkeypatch.setattr(tasks_module, "_run_process_outbox", mock_runner)

    result = process_outbox_task.delay(limit=10)
    assert result.successful() is True
    assert result.get() == 4
    mock_runner.assert_awaited_once_with(10)


@pytest.mark.unit
def test_check_submission_plagiarism_task_eager_and_invalid_uuid(monkeypatch):
    submission_id = uuid4()
    mock_runner = AsyncMock(
        return_value={"status": "COMPLETED", "similarity": 0.05, "degraded": False}
    )
    monkeypatch.setattr(tasks_module, "_run_check_plagiarism", mock_runner)

    result = check_submission_plagiarism_task.delay(str(submission_id))
    assert result.successful() is True
    assert result.get()["status"] == "COMPLETED"
    mock_runner.assert_awaited_once_with(submission_id)

    with pytest.raises(ValueError):
        check_submission_plagiarism_task.delay("not-a-valid-uuid")


@pytest.mark.unit
def test_retry_failed_outbox_task_eager(monkeypatch):
    mock_runner = AsyncMock(return_value=2)
    monkeypatch.setattr(tasks_module, "_run_retry_failed_outbox", mock_runner)

    result = retry_failed_outbox_task.delay(limit=5)
    assert result.successful() is True
    assert result.get() == 2
    mock_runner.assert_awaited_once_with(5)


@pytest.mark.integration
def test_cleanup_expired_records_task_eager_with_sqlite(
    monkeypatch, tmp_path: Path
):
    db_file = tmp_path / "celery_cleanup.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    def _make_engine():
        return create_async_engine(db_url, poolclass=NullPool)

    async def _seed_db():
        engine = _make_engine()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        session_factory = async_sessionmaker(
            bind=engine, class_=AsyncSession, expire_on_commit=False
        )
        old_time = utc_now() - timedelta(days=10)
        async with SqlAlchemyUnitOfWork(session_factory) as uow:
            await uow.outbox.add(
                OutboxMessage(
                    event_type="submission.created",
                    payload={"submission_id": str(uuid4())},
                    status=OutboxStatus.PROCESSED,
                    created_at=old_time,
                    processed_at=old_time,
                )
            )
            await uow.idempotency.save("webhook:fresh", uuid4())
            await uow.commit()
        await engine.dispose()

    asyncio.run(_seed_db())
    monkeypatch.setattr(tasks_module, "_build_task_engine", _make_engine)
    result = cleanup_expired_records_task.delay(retention_hours=24)
    assert result.successful() is True
    assert result.get() == {"deleted_outbox": 1, "deleted_idempotency": 0}
