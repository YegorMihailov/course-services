import uuid
from contextvars import ContextVar
from typing import Callable, Optional

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from src.application.interfaces import RateLimiter

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="")

_SKIP_RATE_LIMIT_PATHS = frozenset(
    {"/docs", "/redoc", "/openapi.json", "/service", "/service/"}
)


class CorrelationMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = request.headers.get("X-Request-ID")

        if not request_id:
            request_id = str(uuid.uuid4())

        token = request_id_ctx.set(request_id)

        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id

            return response
        finally:
            request_id_ctx.reset(token)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Middleware ограничения частоты запросов с ответом HTTP 429"""

    def __init__(
        self,
        app,
        *,
        enabled: bool,
        max_requests: int,
        window_seconds: int,
        limiter_provider: Callable[[], RateLimiter],
        override_key: Optional[object] = None,
    ) -> None:
        super().__init__(app)
        self._enabled = enabled
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._limiter_provider = limiter_provider
        self._override_key = override_key

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if not self._enabled or request.url.path in _SKIP_RATE_LIMIT_PATHS:
            return await call_next(request)

        provider = self._limiter_provider
        if self._override_key is not None:
            provider = request.app.dependency_overrides.get(
                self._override_key, self._limiter_provider
            )
        limiter = provider()

        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            client_key = forwarded.split(",")[0].strip()
        elif request.client is not None:
            client_key = request.client.host
        else:
            client_key = "unknown"

        allowed, retry_after = await limiter.check_rate_limit(
            key=client_key,
            limit=self._max_requests,
            window_seconds=self._window_seconds,
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                media_type="application/problem+json",
                headers={"Retry-After": str(retry_after)},
                content={
                    "code": "RateLimitExceeded",
                    "message": "Too many requests",
                    "status": 429,
                    "path": request.url.path,
                    "request_id": request_id_ctx.get(),
                },
            )
        return await call_next(request)
