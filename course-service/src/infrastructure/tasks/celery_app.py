from celery import Celery
from celery.schedules import crontab

from src.core.config import get_settings


def create_celery_app() -> Celery:
    """Создаёт и настраивает экземпляр приложения Celery"""
    celery_settings = get_settings().celery
    broker_url = celery_settings.broker_url
    result_backend = celery_settings.result_backend
    task_always_eager = celery_settings.task_always_eager

    app = Celery(
        "course_service",
        broker=broker_url,
        backend=result_backend,
        include=["src.infrastructure.tasks.tasks"],
    )

    app.conf.update(
        task_always_eager=task_always_eager,
        task_eager_propagates=task_always_eager,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        worker_prefetch_multiplier=1,
        task_default_queue="outbox",
        task_routes={
            "course_service.process_outbox": {"queue": "outbox"},
            "course_service.retry_failed_outbox": {"queue": "outbox"},
            "course_service.check_submission_plagiarism": {"queue": "plagiarism"},
            "course_service.cleanup_expired_records": {"queue": "maintenance"},
        },
        beat_schedule={
            "process-outbox-every-10s": {
                "task": "course_service.process_outbox",
                "schedule": 10.0,
                "kwargs": {"limit": 100},
                "options": {"queue": "outbox"},
            },
            "retry-failed-outbox-every-5m": {
                "task": "course_service.retry_failed_outbox",
                "schedule": 300.0,
                "kwargs": {"limit": 50},
                "options": {"queue": "outbox"},
            },
            "cleanup-expired-records-daily": {
                "task": "course_service.cleanup_expired_records",
                "schedule": crontab(hour=3, minute=0),
                "kwargs": {"retention_hours": 168},
                "options": {"queue": "maintenance"},
            },
        },
    )
    return app


celery_app = create_celery_app()
