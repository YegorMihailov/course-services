from fastapi import FastAPI

from src.web.exceptions import register_exception_handlers
from src.web.middleware import CorrelationMiddleware


def create_app(settings, routers, **params):
    app_params = {**settings.app.model_dump(), **params}
    app = FastAPI(**app_params)

    app.add_middleware(CorrelationMiddleware)
    register_exception_handlers(app)

    for router in routers:
        app.include_router(router)

    return app
