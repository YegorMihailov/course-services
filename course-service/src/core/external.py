import asyncio
import logging
from typing import Any, Optional

from src.core.config import get_settings
from src.web.middleware import request_id_ctx

logger = logging.getLogger(__name__)

# Примитив синхронизации для ограничения одновременных внешних запросов
_external_semaphore: Optional[asyncio.Semaphore] = None


def get_external_semaphore() -> asyncio.Semaphore:
    global _external_semaphore
    if _external_semaphore is None:
        settings = get_settings()
        _external_semaphore = asyncio.Semaphore(settings.external.concurrency_limit)
    return _external_semaphore


async def call_external_verification_service(
    submission_data: dict[str, Any],
) -> dict[str, Any]:
    """Асинхронный вызов внешнего сервиса проверки (code-coordinator).

    Реализует:
    1. Ограничение конкурентности через asyncio.Semaphore
    2. Ограничение по таймауту через asyncio.wait_for
    3. Проброс корреляционного идентификатора X-Request-ID
    """
    settings = get_settings()
    semaphore = get_external_semaphore()
    request_id = request_id_ctx.get()

    async with semaphore:
        logger.info(
            "Calling external service (request_id=%s, submission=%s)",
            request_id,
            submission_data.get("id"),
        )
        try:
            result = await asyncio.wait_for(
                _execute_external_request(submission_data, request_id),
                timeout=settings.external.timeout,
            )
            return result
        except asyncio.TimeoutError:
            logger.warning(
                "External service call timed out after %s seconds (request_id=%s)",
                settings.external.timeout,
                request_id,
            )
            return {"status": "FAILED", "error": "External service timeout"}


async def _execute_external_request(
    submission_data: dict[str, Any], request_id: str
) -> dict[str, Any]:
    """Имитация асинхронного сетевого вызова внешнего сервиса."""
    await asyncio.sleep(0.05)  # Небольшая задержка сетевого взаимодействия
    return {
        "status": "PROCESSING",
        "request_id": request_id,
        "processed": True,
    }
