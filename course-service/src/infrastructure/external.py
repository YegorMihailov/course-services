import logging
from typing import Any, Optional
from uuid import UUID

from src.core.config import ExternalServiceSettings, PlagiarismServiceSettings
from src.infrastructure.http import (
    CircuitBreakerOpenError,
    HttpClientPolicy,
    ResilientHttpError,
    ResilientHttpxClient,
)

logger = logging.getLogger(__name__)


def build_verification_http_client(
    settings: ExternalServiceSettings,
) -> ResilientHttpxClient:
    """Создаёт HTTP-клиент с политиками надёжности для code-coordinator"""
    policy = HttpClientPolicy(
        base_url=settings.url,
        connect_timeout=settings.connect_timeout,
        timeout=settings.timeout,
        concurrency_limit=settings.concurrency_limit,
        max_retries=settings.max_retries,
        retry_backoff_base=settings.retry_backoff_base,
        retry_jitter=settings.retry_jitter,
        circuit_breaker_threshold=settings.circuit_breaker_threshold,
        circuit_breaker_recovery_seconds=settings.circuit_breaker_recovery_seconds,
    )
    return ResilientHttpxClient(policy)


def build_plagiarism_http_client(
    settings: PlagiarismServiceSettings,
) -> ResilientHttpxClient:
    """Создаёт HTTP-клиент с политиками надёжности для plagiarism-service"""
    policy = HttpClientPolicy(
        base_url=settings.url,
        connect_timeout=settings.connect_timeout,
        timeout=settings.timeout,
        concurrency_limit=settings.concurrency_limit,
        max_retries=settings.max_retries,
        retry_backoff_base=settings.retry_backoff_base,
        retry_jitter=settings.retry_jitter,
        circuit_breaker_threshold=settings.circuit_breaker_threshold,
        circuit_breaker_recovery_seconds=settings.circuit_breaker_recovery_seconds,
    )
    return ResilientHttpxClient(policy)


class ExternalVerificationAdapter:
    """ACL-адаптер внешнего сервиса проверки code-coordinator"""

    def __init__(self, client: Optional[ResilientHttpxClient] = None) -> None:
        self._client = client

    async def verify_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        if self._client is None:
            raise RuntimeError("HTTP client is not configured for verification adapter")

        external_payload = {
            "submission_id": str(submission_id),
            "repository_url": repository_url,
        }
        try:
            response = await self._client.request(
                "POST",
                "/api/v1/verifications",
                json=external_payload,
                idempotency_key=str(submission_id),
            )
            data = response.json() if response.content else {}
            status = str(data.get("status", "PROCESSING")).upper()
            if status not in {"PROCESSING", "COMPLETED", "FAILED"}:
                status = "PROCESSING"
            return {
                "status": status,
                "processed": True,
                "external_job_id": data.get("job_id"),
            }
        except (CircuitBreakerOpenError, ResilientHttpError) as exc:
            logger.warning(
                "External verification failed for submission %s: %s",
                submission_id,
                exc.message,
            )
            return {
                "status": "FAILED",
                "processed": False,
                "error": exc.message,
            }


class ExternalPlagiarismAdapter:
    """ACL-адаптер внешнего сервиса анализа заимствований plagiarism-service"""

    def __init__(self, client: ResilientHttpxClient) -> None:
        self._client = client

    async def check_submission(
        self, submission_id: UUID, repository_url: str
    ) -> dict[str, Any]:
        external_payload = {
            "submission_id": str(submission_id),
            "repository_url": repository_url,
        }
        try:
            response = await self._client.request(
                "POST",
                "/api/v1/checks",
                json=external_payload,
                idempotency_key=str(submission_id),
            )
            data = response.json() if response.content else {}
            return {
                "status": str(data.get("status", "QUEUED")),
                "similarity": data.get("similarity"),
                "degraded": False,
            }
        except (CircuitBreakerOpenError, ResilientHttpError) as exc:
            logger.warning(
                "Plagiarism check degraded for submission %s: %s",
                submission_id,
                exc.message,
            )
            return {
                "status": "DEGRADED",
                "similarity": None,
                "degraded": True,
                "error": exc.message,
            }
