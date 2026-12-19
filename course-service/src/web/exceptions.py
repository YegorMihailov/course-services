from fastapi import FastAPI
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request

from src.domain.exceptions import (
    BusinessRuleError,
    ConflictError,
    DomainError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from src.web.middleware import request_id_ctx

_DOMAIN_STATUS_MAP: dict[type[DomainError], int] = {
    NotFoundError: 404,
    BusinessRuleError: 400,
    ForbiddenError: 403,
    ConflictError: 409,
    UnauthorizedError: 401,
}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_exception_handler(request: Request, exc: DomainError):
        status_code = _DOMAIN_STATUS_MAP.get(type(exc), 400)
        return JSONResponse(
            status_code=status_code,
            media_type="application/problem+json",
            content={
                "code": exc.code,
                "message": exc.message,
                "status": status_code,
                "path": request.url.path,
                "request_id": request_id_ctx.get(),
            },
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            media_type="application/problem+json",
            content={
                "code": exc.__class__.__name__,
                "message": str(exc.detail),
                "status": exc.status_code,
                "path": request.url.path,
                "request_id": request_id_ctx.get(),
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ):
        return JSONResponse(
            status_code=400,
            media_type="application/problem+json",
            content={
                "code": "ValidationError",
                "message": str(exc.errors()),
                "status": 400,
                "path": request.url.path,
                "request_id": request_id_ctx.get(),
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        return JSONResponse(
            status_code=500,
            media_type="application/problem+json",
            content={
                "code": "InternalServerError",
                "message": "Внутренняя ошибка сервера",
                "status": 500,
                "path": request.url.path,
                "request_id": request_id_ctx.get(),
            },
        )
