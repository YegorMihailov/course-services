from src.web.routers.assignments import assignments_router
from src.web.routers.courses import courses_router
from src.web.routers.service import service_router
from src.web.routers.submissions import submissions_router
from src.web.routers.webhooks import webhooks_router

__all__ = [
    "assignments_router",
    "courses_router",
    "service_router",
    "submissions_router",
    "webhooks_router",
]
