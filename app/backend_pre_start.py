"""Waits for Postgres to accept connections (hosted databases can be slow on first connect)."""
import asyncio
import logging

from sqlalchemy import text
from tenacity import after_log, before_log, retry, stop_after_attempt, wait_fixed

from app.core.db import engine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@retry(stop=stop_after_attempt(40), wait=wait_fixed(3),
       before=before_log(logger, logging.INFO), after=after_log(logger, logging.WARN))
async def wait_for_db() -> None:
    async with engine.connect() as conn:
        await conn.execute(text("select 1"))


async def main() -> None:
    logger.info("Waiting for the database...")
    await wait_for_db()
    await engine.dispose()
    logger.info("Database is ready")


if __name__ == "__main__":
    asyncio.run(main())
