import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.web.dependencies import (
    get_db_engine,
    get_plagiarism_http_client,
    get_redis_client,
    get_verification_http_client,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan_service_router(app: FastAPI):
    logger.debug("Lifespan (service router) startup")
    yield
    logger.debug("Lifespan (service router) shutdown")


@asynccontextmanager
async def lifespan_app(app: FastAPI):
    logger.debug("Lifespan (app) startup")
    yield
    await get_verification_http_client().aclose()
    await get_plagiarism_http_client().aclose()
    await get_redis_client().aclose()
    await get_db_engine().dispose()
    logger.debug("Lifespan (app) shutdown")
