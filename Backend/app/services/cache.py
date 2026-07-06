"""
Redis JSON cache helpers for expensive read endpoints (stats, trends).

Fail-open by design: if Redis is unreachable, callers just recompute —
the cache must never take an endpoint down.
"""

import json
import logging
from typing import Any, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 300

_client = None


def _get_client():
    global _client
    if _client is None:
        import redis.asyncio as aioredis

        _client = aioredis.from_url(
            settings.redis_url, decode_responses=True, socket_timeout=2
        )
    return _client


async def cache_get(key: str) -> Optional[Any]:
    try:
        raw = await _get_client().get(key)
        return json.loads(raw) if raw else None
    except Exception as exc:
        logger.debug(f"cache_get({key}) skipped: {exc}")
        return None


async def cache_set(key: str, value: Any, ttl: int = DEFAULT_TTL_SECONDS) -> None:
    try:
        await _get_client().set(key, json.dumps(value, default=str), ex=ttl)
    except Exception as exc:
        logger.debug(f"cache_set({key}) skipped: {exc}")


async def cache_delete(*keys: str) -> None:
    try:
        await _get_client().delete(*keys)
    except Exception as exc:
        logger.debug(f"cache_delete skipped: {exc}")
