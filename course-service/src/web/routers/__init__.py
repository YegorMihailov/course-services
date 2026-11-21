from src.web.routers.assignments import assignments_router
from src.web.routers.courses import courses_router
from src.web.routers.service import service_router
from src.web.routers.submissions import submissions_router

__all__ = [
    "service_router",
    "courses_router",
    "assignments_router",
    "submissions_router",
]
