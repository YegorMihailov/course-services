from fastapi import FastAPI

from src.web.dependencies import get_rate_limiter
from src.web.exceptions import register_exception_handlers
from src.web.middleware import CorrelationMiddleware, RateLimitMiddleware


def create_app(settings, routers, **params):
    app_params = {**settings.app.model_dump(), **params}
    app = FastAPI(**app_params)

    app.add_middleware(
        RateLimitMiddleware,
        enabled=settings.rate_limit.enabled,
        max_requests=settings.rate_limit.max_requests,
        window_seconds=settings.rate_limit.window_seconds,
        limiter_provider=get_rate_limiter,
        override_key=get_rate_limiter,
    )
    app.add_middleware(CorrelationMiddleware)
    register_exception_handlers(app)

    for router in routers:
        app.include_router(router)

    return app
