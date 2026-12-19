import asyncio
import logging
import random
from dataclasses import dataclass
from typing import Any, Mapping, Optional

import httpx

from src.infrastructure.http.resilience import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    ResilientHttpError,
)
from src.web.middleware import request_id_ctx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class HttpClientPolicy:
    """Конфигурация политик надёжности HTTP-клиента"""

    base_url: str
    connect_timeout: float = 1.0
    timeout: float = 3.0
    concurrency_limit: int = 5
    max_retries: int = 3
    retry_backoff_base: float = 0.2
    retry_jitter: float = 0.1
    circuit_breaker_threshold: int = 5
    circuit_breaker_recovery_seconds: float = 30.0


class ResilientHttpxClient:
    """Асинхронный HTTP-клиент на базе httpx с политиками надёжности"""

    def __init__(
        self,
        policy: HttpClientPolicy,
        *,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._policy = policy
        self._semaphore = asyncio.Semaphore(max(1, policy.concurrency_limit))
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=policy.circuit_breaker_threshold,
            recovery_timeout=policy.circuit_breaker_recovery_seconds,
        )
        self._client = httpx.AsyncClient(
            base_url=policy.base_url,
            timeout=httpx.Timeout(
                timeout=policy.timeout,
                connect=policy.connect_timeout,
            ),
            limits=httpx.Limits(
                max_connections=max(2, policy.concurrency_limit * 2),
                max_keepalive_connections=max(1, policy.concurrency_limit),
            ),
            transport=transport,
        )

    @property
    def circuit_breaker(self) -> CircuitBreaker:
        return self._circuit_breaker

    async def __aenter__(self) -> "ResilientHttpxClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Закрывает внутренний пул соединений httpx"""
        await self._client.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json: Optional[Any] = None,
        headers: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
    ) -> httpx.Response:
        """Выполняет HTTP-запрос с Bulkhead, Circuit Breaker, Retry и Timeout"""
        if not self._circuit_breaker.allow_request():
            raise CircuitBreakerOpenError(
                f"Circuit breaker is OPEN for {self._policy.base_url}"
            )

        req_headers: dict[str, str] = dict(headers or {})
        rid = request_id_ctx.get()
        if rid and "X-Request-ID" not in req_headers:
            req_headers["X-Request-ID"] = rid
        if idempotency_key and "Idempotency-Key" not in req_headers:
            req_headers["Idempotency-Key"] = idempotency_key

        async with self._semaphore:
            return await self._execute_with_retry(
                method=method,
                path=path,
                params=params,
                json=json,
                headers=req_headers,
            )

    async def _execute_with_retry(
        self,
        *,
        method: str,
        path: str,
        params: Optional[Mapping[str, Any]],
        json: Optional[Any],
        headers: dict[str, str],
    ) -> httpx.Response:
        total_attempts = 1 + max(0, self._policy.max_retries)
        last_error: Optional[ResilientHttpError] = None

        for attempt in range(total_attempts):
            try:
                response = await self._client.request(
                    method=method,
                    url=path,
                    params=params,
                    json=json,
                    headers=headers,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = ResilientHttpError(
                    f"Transport/timeout error calling {method} {path}: {exc}",
                    cause=exc,
                )
                logger.warning(
                    "HTTP attempt %s/%s failed (%s %s): %s",
                    attempt + 1,
                    total_attempts,
                    method,
                    path,
                    exc,
                )
            else:
                if response.status_code in RETRYABLE_STATUS_CODES:
                    last_error = ResilientHttpError(
                        f"Retryable status {response.status_code} from {method} {path}",
                        status_code=response.status_code,
                    )
                    logger.warning(
                        "HTTP attempt %s/%s returned %s (%s %s)",
                        attempt + 1,
                        total_attempts,
                        response.status_code,
                        method,
                        path,
                    )
                elif 400 <= response.status_code < 500:
                    # Ошибки клиента 4xx не являются транзиентными и не ретраятся
                    self._circuit_breaker.record_success()
                    raise ResilientHttpError(
                        f"Client error {response.status_code} from {method} {path}",
                        status_code=response.status_code,
                    )
                else:
                    self._circuit_breaker.record_success()
                    return response

            if attempt + 1 < total_attempts:
                delay = self._policy.retry_backoff_base * (2**attempt)
                if self._policy.retry_jitter > 0:
                    delay += random.uniform(0.0, self._policy.retry_jitter)
                await asyncio.sleep(delay)

        self._circuit_breaker.record_failure()
        assert last_error is not None
        raise last_error
