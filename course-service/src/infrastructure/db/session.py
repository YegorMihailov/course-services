from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.core.config import Settings


def build_engine(settings: Settings) -> AsyncEngine:
    """Создаёт асинхронный движок SQLAlchemy из настроек"""
    return create_async_engine(
        settings.db.url,
        echo=settings.db.echo,
        pool_pre_ping=True,
    )


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Создаёт фабрику асинхронных сессий SQLAlchemy"""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
