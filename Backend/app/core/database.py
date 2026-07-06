from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency — one session per request."""
    async with get_session() as session:
        yield session


def create_task_engine() -> AsyncEngine:
    """
    Engine for Celery tasks.

    Each task runs inside its own asyncio.run() event loop, and asyncpg
    connections cannot be shared across loops — so tasks create a fresh
    engine (NullPool, no reuse) and dispose it when done.
    """
    return create_async_engine(
        settings.database_url,
        echo=False,
        poolclass=NullPool,
    )
