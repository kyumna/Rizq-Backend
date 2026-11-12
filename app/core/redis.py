"""Async Redis helper. Redis is a cache and the Celery broker, never the source of truth,
so every helper degrades gracefully when Redis is unreachable."""
import asyncio
import json
import logging
from typing import Any, Awaitable, Callable

import redis.asyncio as aioredis

from app.core.config import settings

logger = logging.getLogger(__name__)

# One client per running event loop. Celery tasks each run in their own loop
# (asyncio.run), and a redis.asyncio client must not be shared across loops.
_clients: dict[int, aioredis.Redis] = {}


def get_redis() -> aioredis.Redis:
    loop_id = id(asyncio.get_running_loop())
    client = _clients.get(loop_id)
    if client is None:
        client = aioredis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=2.5,
        )
        _clients[loop_id] = client
    return client


async def close_redis() -> None:
    client = _clients.pop(id(asyncio.get_running_loop()), None)
    if client is not None:
        try:
            await client.aclose()
        except Exception:  # pragma: no cover
            pass


async def cache_get_json(key: str) -> Any | None:
    try:
        raw = await get_redis().get(key)
        return json.loads(raw) if raw else None
    except Exception as exc:
        logger.debug("redis get failed for %s: %s", key, exc)
        return None


async def cache_set_json(key: str, value: Any, ttl: int) -> None:
    try:
        await get_redis().set(key, json.dumps(value, default=str), ex=ttl)
    except Exception as exc:
        logger.debug("redis set failed for %s: %s", key, exc)


async def user_cache_version(user_id: str) -> int:
    try:
        v = await get_redis().get(f"rizq:cachever:{user_id}")
        return int(v) if v else 0
    except Exception:
        return 0


async def bump_user_cache(user_id: str) -> None:
    """Invalidate every cached summary/dashboard for a user (call after any write)."""
    try:
        await get_redis().incr(f"rizq:cachever:{user_id}")
    except Exception as exc:
        logger.debug("redis bump failed: %s", exc)


async def user_cached(
    user_id: str, name: str, ttl: int, factory: Callable[[], Awaitable[Any]]
) -> Any:
    """Cache `factory()` for an hour (default), invalidated whenever the user writes data."""
    version = await user_cache_version(user_id)
    key = f"rizq:{user_id}:v{version}:{name}"
    hit = await cache_get_json(key)
    if hit is not None:
        return hit
    value = await factory()
    await cache_set_json(key, value, ttl)
    return value
