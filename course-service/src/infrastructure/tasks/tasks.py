import asyncio
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.application.use_cases import (
    CheckSubmissionPlagiarismUseCase,
    CleanupMaintenanceUseCase,
    ProcessOutboxUseCase,
    RetryFailedOutboxUseCase,
)
from src.core.config import get_settings
from src.domain.exceptions import NotFoundError
from src.infrastructure.db import SqlAlchemyUnitOfWork
from src.infrastructure.external import (
    ExternalPlagiarismAdapter,
    ExternalVerificationAdapter,
    build_plagiarism_http_client,
    build_verification_http_client,
)
from src.infrastructure.tasks.celery_app import celery_app


def _build_task_engine():
    settings = get_settings()
    return create_async_engine(
        settings.db.url,
        echo=settings.db.echo,
        poolclass=NullPool,
    )


def _build_task_uow(engine: Any) -> SqlAlchemyUnitOfWork:
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    return SqlAlchemyUnitOfWork(session_factory)


async def _run_process_outbox(limit: int) -> int:
    settings = get_settings()
    engine = _build_task_engine()
    try:
        uow = _build_task_uow(engine)
        async with build_verification_http_client(settings.external) as http_client:
            gateway = ExternalVerificationAdapter(http_client)
            return await ProcessOutboxUseCase(
                uow=uow, verification_gateway=gateway
            ).execute(limit=limit)
    finally:
        await engine.dispose()


async def _run_check_plagiarism(submission_id: UUID) -> dict[str, Any]:
    settings = get_settings()
    engine = _build_task_engine()
    try:
        uow = _build_task_uow(engine)
        async with build_plagiarism_http_client(settings.plagiarism) as http_client:
            gateway = ExternalPlagiarismAdapter(http_client)
            return await CheckSubmissionPlagiarismUseCase(
                uow=uow, plagiarism_gateway=gateway
            ).execute(submission_id)
    finally:
        await engine.dispose()


async def _run_retry_failed_outbox(limit: int) -> int:
    settings = get_settings()
    engine = _build_task_engine()
    try:
        uow = _build_task_uow(engine)
        async with build_verification_http_client(settings.external) as http_client:
            gateway = ExternalVerificationAdapter(http_client)
            return await RetryFailedOutboxUseCase(
                uow=uow, verification_gateway=gateway
            ).execute(limit=limit)
    finally:
        await engine.dispose()


async def _run_cleanup_expired_records(retention_hours: int) -> dict[str, int]:
    engine = _build_task_engine()
    try:
        uow = _build_task_uow(engine)
        result = await CleanupMaintenanceUseCase(uow).execute(
            retention_hours=retention_hours
        )
        return {
            "deleted_outbox": result.deleted_outbox,
            "deleted_idempotency": result.deleted_idempotency,
        }
    finally:
        await engine.dispose()


@celery_app.task(
    name="course_service.process_outbox",
    acks_late=True,
    reject_on_worker_lost=True,
    autoretry_for=(Exception,),
    max_retries=3,
    retry_backoff=10,
    retry_backoff_max=60,
    retry_jitter=True,
    soft_time_limit=30,
    time_limit=60,
)
def process_outbox_task(limit: int = 100) -> int:
    """Обрабатывает очередь PENDING сообщений Transactional Outbox"""
    return asyncio.run(_run_process_outbox(limit))


@celery_app.task(
    name="course_service.check_submission_plagiarism",
    acks_late=True,
    reject_on_worker_lost=True,
    autoretry_for=(Exception,),
    dont_autoretry_for=(ValueError,),
    max_retries=2,
    retry_backoff=30,
    retry_backoff_max=120,
    retry_jitter=True,
    soft_time_limit=30,
    time_limit=45,
)
def check_submission_plagiarism_task(submission_id: str) -> dict[str, Any]:
    """Запускает фоновую проверку решения на заимствования"""
    parsed_id = UUID(submission_id)
    try:
        return asyncio.run(_run_check_plagiarism(parsed_id))
    except NotFoundError:
        return {"status": "NOT_FOUND", "submission_id": submission_id}


@celery_app.task(
    name="course_service.retry_failed_outbox",
    acks_late=True,
    reject_on_worker_lost=True,
    autoretry_for=(Exception,),
    max_retries=2,
    retry_backoff=60,
    retry_backoff_max=240,
    retry_jitter=True,
    soft_time_limit=45,
    time_limit=90,
)
def retry_failed_outbox_task(limit: int = 50) -> int:
    """Повторно отправляет сбойные сообщения Outbox со статусом FAILED"""
    return asyncio.run(_run_retry_failed_outbox(limit))


@celery_app.task(
    name="course_service.cleanup_expired_records",
    acks_late=True,
    reject_on_worker_lost=True,
    autoretry_for=(Exception,),
    max_retries=1,
    default_retry_delay=300,
    soft_time_limit=120,
    time_limit=180,
)
def cleanup_expired_records_task(retention_hours: int = 168) -> dict[str, int]:
    """Удаляет устаревшие ключи идемпотентности и обработанные сообщения outbox"""
    return asyncio.run(_run_cleanup_expired_records(retention_hours))
