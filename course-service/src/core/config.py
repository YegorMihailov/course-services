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
    """Настройки внешнего сервиса проверки"""

    url: str = "http://127.0.0.1:8889"
    connect_timeout: float = 1.0
    timeout: float = 3.0
    concurrency_limit: int = 5
    max_retries: int = 3
    retry_backoff_base: float = 0.2
    retry_jitter: float = 0.1
    circuit_breaker_threshold: int = 5
    circuit_breaker_recovery_seconds: float = 30.0


class PlagiarismServiceSettings(BaseSettings):
    """Настройки внешнего сервиса проверки заимствований"""

    url: str = "http://127.0.0.1:8890"
    connect_timeout: float = 1.0
    timeout: float = 5.0
    concurrency_limit: int = 3
    max_retries: int = 2
    retry_backoff_base: float = 0.3
    retry_jitter: float = 0.1
    circuit_breaker_threshold: int = 3
    circuit_breaker_recovery_seconds: float = 60.0


class WebhookSettings(BaseSettings):
    """Настройки безопасности входящих webhook-уведомлений"""

    secret: str = "webhook-supersecret-hmac-key-for-course-service"
    max_timestamp_skew_seconds: int = 300


class SecuritySettings(BaseSettings):
    """Настройки безопасности и JWT"""

    jwt_secret: str = "supersecretkey-with-at-least-32-bytes-length-for-hmac-sha256"
    jwt_algorithm: str = "HS256"


class DatabaseSettings(BaseSettings):
    """Настройки подключения к базе данных"""

    url: str = "sqlite+aiosqlite:///./course_service.db"
    echo: bool = False


@final
class Settings(BaseSettings):
    app: AppSettings = AppSettings()
    external: ExternalServiceSettings = ExternalServiceSettings()
    plagiarism: PlagiarismServiceSettings = PlagiarismServiceSettings()
    webhook: WebhookSettings = WebhookSettings()
    security: SecuritySettings = SecuritySettings()
    db: DatabaseSettings = DatabaseSettings()

    model_config = SettingsConfigDict(
        extra="allow",
        env_file=".env",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
    )


@functools.lru_cache
def get_settings() -> Settings:
    return Settings()
