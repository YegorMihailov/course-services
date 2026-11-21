import functools
from typing import final

from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    title: str = "Course service title"
    description: str = "Course service description"
    summary: str = "Course service summary"
    version: str = "0.1.0"
    debug: bool = False
    docs_url: str = "/docs"
    redoc_url: str = "/redoc"
    openapi_url: str = "/openapi.json"


class ExternalServiceSettings(BaseSettings):
    """Настройки внешнего сервиса (таймаут и ограничение конкурентности)."""

    url: str = "http://127.0.0.1:8889"
    timeout: float = 3.0
    concurrency_limit: int = 5


class SecuritySettings(BaseSettings):
    """Настройки безопасности и JWT."""

    jwt_secret: str = "supersecretkey-with-at-least-32-bytes-length-for-hmac-sha256"
    jwt_algorithm: str = "HS256"


@final
class Settings(BaseSettings):
    app: AppSettings = AppSettings()
    external: ExternalServiceSettings = ExternalServiceSettings()
    security: SecuritySettings = SecuritySettings()

    model_config = SettingsConfigDict(
        extra="allow",
        env_file=".env",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
    )


@functools.lru_cache
def get_settings() -> Settings:
    return Settings()
