from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import settings

# --- Engine ---
# echo=True logs all SQL in local dev so you can see exactly what queries run.
# pool_pre_ping checks the connection is alive before using it from the pool
# (important on hosted Postgres (Supabase, Neon), which can drop idle connections).
if settings.SERVERLESS:
    # Each invocation may run in a fresh process or event loop, so keep no connections open.
    engine = create_async_engine(
        str(settings.SQLALCHEMY_DATABASE_URI),
        echo=False,
        poolclass=NullPool,
        connect_args=settings.db_connect_args,
    )
else:
    engine = create_async_engine(
        str(settings.SQLALCHEMY_DATABASE_URI),
        echo=False,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        pool_recycle=300,
        connect_args=settings.db_connect_args,
    )

# --- Session factory ---
# expire_on_commit=False lets us read model attributes after await session.commit()
# without needing to re-query the DB.
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


# --- FastAPI dependency ---
# Inject this into any route: async def my_route(db: AsyncSession = Depends(get_db))
# It auto-commits on success and rolls back on any exception.
async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def task_session() -> AsyncIterator[AsyncSession]:
    """
    Session for Celery tasks. Every task runs inside its own asyncio.run() event loop,
    and asyncpg connections cannot be shared across loops, so each task gets a
    short-lived engine with no pooling.
    """
    task_engine = create_async_engine(
        str(settings.SQLALCHEMY_DATABASE_URI),
        poolclass=NullPool,
        connect_args=settings.db_connect_args,
    )
    maker = async_sessionmaker(bind=task_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
    finally:
        await task_engine.dispose()
