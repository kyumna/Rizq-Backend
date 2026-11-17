"""Shared-state helper. Two interchangeable backends:

* Redis (REDIS_URL set): used by the Docker deployment, where Redis is also the Celery broker.
* Postgres (REDIS_URL empty): used on serverless hosts such as Vercel, where no Redis exists.
  Only a handful of things are stored (revoked tokens, login-attempt counters, one-time job
  locks, the gold/silver price cache), so a small `kv_store` table is plenty.

It is a cache and a throttle, never the source of truth, so every helper degrades gracefully
when the backend is unreachable."""
import asyncio
import json
import logging
from typing import Any, Awaitable, Callable

from sqlalchemy import text

from app.core.config import settings

logger = logging.getLogger(__name__)


def use_redis() -> bool:
    return bool(settings.REDIS_URL)


class PgKV:
    """The subset of the redis.asyncio API this app uses, backed by the kv_store table."""

    @staticmethod
    async def _exec(sql: str, **params):
        from app.core.db import engine

        async with engine.begin() as conn:
            return await conn.execute(text(sql), params)

    async def get(self, key: str) -> str | None:
        r = await self._exec(
            "select value from kv_store where key = :k and (expires_at is null or expires_at > now())", k=key
        )
        row = r.first()
        return row[0] if row else None

    async def exists(self, key: str) -> int:
        return 1 if await self.get(key) is not None else 0

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False):
        exp = "now() + (cast(:ex as double precision) * interval '1 second')" if ex else "null"
        params = {"k": key, "v": str(value)}
        if ex:
            params["ex"] = float(ex)
        if nx:
            r = await self._exec(
                f"insert into kv_store (key, value, expires_at) values (:k, :v, {exp}) "
                "on conflict (key) do update set value = excluded.value, expires_at = excluded.expires_at "
                "where kv_store.expires_at is not null and kv_store.expires_at <= now() returning 1",
                **params,
            )
            return True if r.first() else None
        await self._exec(
            f"insert into kv_store (key, value, expires_at) values (:k, :v, {exp}) "
            "on conflict (key) do update set value = excluded.value, expires_at = excluded.expires_at",
            **params,
        )
        return True

    async def delete(self, *keys: str) -> int:
        n = 0
        for k in keys:
            r = await self._exec("delete from kv_store where key = :k", k=k)
            n += r.rowcount or 0
        return n

    async def incr(self, key: str) -> int:
        r = await self._exec(
            "insert into kv_store (key, value, expires_at) values (:k, '1', null) "
            "on conflict (key) do update set "
            "value = case when kv_store.expires_at is not null and kv_store.expires_at <= now() "
            "then '1' else ((kv_store.value)::bigint + 1)::text end, "
            "expires_at = case when kv_store.expires_at is not null and kv_store.expires_at <= now() "
            "then null else kv_store.expires_at end returning value",
            k=key,
        )
        return int(r.scalar_one())

    async def expire(self, key: str, ttl: int) -> None:
        await self._exec(
            "update kv_store set expires_at = now() + (cast(:ttl as double precision) * interval '1 second') "
            "where key = :k",
            k=key, ttl=float(ttl),
        )

    async def ping(self) -> bool:
        await self._exec("select 1")
        return True

    async def flushdb(self) -> None:
        await self._exec("delete from kv_store")

    async def purge_expired(self) -> int:
        r = await self._exec("delete from kv_store where expires_at is not null and expires_at <= now()")
        return r.rowcount or 0


_pgkv = PgKV()

# One client per running event loop. Celery tasks each run in their own loop
# (asyncio.run), and a redis.asyncio client must not be shared across loops.
_clients: dict[int, Any] = {}


def get_redis():
    if not use_redis():
        return _pgkv
    import redis.asyncio as aioredis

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
    if not use_redis():
        return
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
    if not use_redis():
        return 0
    try:
        v = await get_redis().get(f"rizq:cachever:{user_id}")
        return int(v) if v else 0
    except Exception:
        return 0


async def bump_user_cache(user_id: str) -> None:
    """Invalidate every cached summary/dashboard for a user (call after any write)."""
    if not use_redis():
        return
    try:
        await get_redis().incr(f"rizq:cachever:{user_id}")
    except Exception as exc:
        logger.debug("redis bump failed: %s", exc)


async def user_cached(
    user_id: str, name: str, ttl: int, factory: Callable[[], Awaitable[Any]]
) -> Any:
    """Cache `factory()` for an hour (default), invalidated whenever the user writes data."""
    if not use_redis():
        # Serverless mode: a database round trip for the cache costs as much as recomputing.
        return await factory()
    version = await user_cache_version(user_id)
    key = f"rizq:{user_id}:v{version}:{name}"
    hit = await cache_get_json(key)
    if hit is not None:
        return hit
    value = await factory()
    await cache_set_json(key, value, ttl)
    return value
