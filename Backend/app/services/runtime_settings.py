"""
Runtime-tunable settings, shared across processes via Redis.

The pydantic Settings object is frozen at process start from .env; the
app-settings UI needs changes (LLM provider, model names) to take effect
immediately in the API *and* the Celery workers. Overrides live in a Redis
hash and are layered over the env values. API keys are deliberately NOT
overridable here — they stay in .env only.

Fail-open: if Redis is unreachable, the last-seen overrides (or none) are
used and the env values win.
"""

import logging
import time

from app.core.config import settings as env_settings

logger = logging.getLogger(__name__)

REDIS_KEY = "runtime_settings"
CACHE_TTL_SECONDS = 5.0

# The only keys the UI may override.
ALLOWED_KEYS = {
    "llm_provider",
    "groq_model",
    "groq_fast_model",
    "anthropic_model",
    "openai_model",
}

_cache: dict = {"data": {}, "at": 0.0}


def _client():
    import redis

    return redis.Redis.from_url(
        env_settings.redis_url, decode_responses=True, socket_timeout=2
    )


def get_overrides(force: bool = False) -> dict:
    """Current overrides (cached briefly — called on every LLM request)."""
    now = time.time()
    if not force and now - _cache["at"] < CACHE_TTL_SECONDS:
        return _cache["data"]
    try:
        data = _client().hgetall(REDIS_KEY) or {}
        data = {k: v for k, v in data.items() if k in ALLOWED_KEYS}
        _cache.update(data=data, at=now)
    except Exception as exc:
        logger.warning(f"runtime_settings: redis read failed: {exc}")
        _cache["at"] = now  # don't hammer a dead redis
    return _cache["data"]


def set_overrides(values: dict) -> dict:
    """Persist overrides; empty string clears a key back to the env value."""
    values = {k: (v or "").strip() for k, v in values.items() if k in ALLOWED_KEYS}
    to_set = {k: v for k, v in values.items() if v}
    to_clear = [k for k, v in values.items() if not v]

    client = _client()
    if to_set:
        client.hset(REDIS_KEY, mapping=to_set)
    if to_clear:
        client.hdel(REDIS_KEY, *to_clear)
    return get_overrides(force=True)


def effective(name: str) -> str:
    """Override if present, else the env-configured value."""
    if name in ALLOWED_KEYS:
        override = get_overrides().get(name)
        if override:
            return override
    return getattr(env_settings, name)
