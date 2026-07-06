"""
LLM completion service — provider-agnostic JSON completions.

Providers (picked by settings.llm_provider, "auto" = first configured):
    groq      → free tier, OpenAI-compatible API (base_url override)
    anthropic → Claude models
    openai    → GPT models

Groq uses two models: settings.groq_model for heavy reasoning (trends,
ideas) and settings.groq_fast_model for the high-volume per-article
classification (pass fast=True) — the fast model has much higher free-tier
rate limits.

SDKs are imported lazily so processes that never call an LLM don't need
them importable. If no key is configured the agents log and skip instead
of crashing, so scraping and the API keep working without AI keys.
"""

import json
import logging
import re
from typing import Any, Optional

from app.core.config import settings
from app.services.runtime_settings import effective

logger = logging.getLogger(__name__)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def pick_provider(
    explicit: str,
    groq_key: str,
    anthropic_key: str,
    openai_key: str,
) -> Optional[str]:
    """Resolve which provider to use (pure — unit-testable).

    An explicit provider is honoured only if its key is present;
    "auto" walks groq → anthropic → openai."""
    explicit = (explicit or "auto").strip().lower()
    keys = {"groq": groq_key, "anthropic": anthropic_key, "openai": openai_key}

    if explicit in keys:
        return explicit if keys[explicit] else None

    for provider in ("groq", "anthropic", "openai"):
        if keys[provider]:
            return provider
    return None


def resolve_provider() -> Optional[str]:
    # llm_provider can be switched at runtime from the app-settings UI;
    # API keys always come from the environment
    return pick_provider(
        effective("llm_provider"),
        settings.groq_api_key,
        settings.anthropic_api_key,
        settings.openai_api_key,
    )


def llm_available() -> bool:
    return resolve_provider() is not None


def extract_json(text: str) -> Any:
    """
    Pull a JSON object/array out of an LLM reply.

    Handles: raw JSON, ```json fenced blocks, and JSON embedded in
    surrounding prose. Raises ValueError when nothing parses.
    """
    if not text or not text.strip():
        raise ValueError("empty LLM response")
    text = text.strip()

    # 1) The whole reply is JSON
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2) Fenced code block
    match = _FENCE_RE.search(text)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # 3) First {...} or [...] span in the text
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue

    raise ValueError(f"no JSON found in LLM response: {text[:200]!r}")


async def complete_json(
    system: str, user: str, max_tokens: int = 2000, fast: bool = False
) -> Any:
    """One LLM call, parsed to JSON.

    fast=True routes to the cheaper/high-rate-limit model where the
    provider has one (Groq); other providers ignore it.
    Raises if no provider is configured."""
    provider = resolve_provider()
    if provider == "groq":
        text = await _groq_complete(system, user, max_tokens, fast)
    elif provider == "anthropic":
        text = await _anthropic_complete(system, user, max_tokens)
    elif provider == "openai":
        text = await _openai_complete(system, user, max_tokens)
    else:
        raise RuntimeError(
            "No LLM configured — set GROQ_API_KEY, ANTHROPIC_API_KEY "
            "or OPENAI_API_KEY"
        )
    return extract_json(text)


async def _groq_complete(
    system: str, user: str, max_tokens: int, fast: bool
) -> str:
    """Groq speaks the OpenAI chat API — same SDK, different base_url."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=settings.groq_api_key, base_url=GROQ_BASE_URL)
    model = effective("groq_fast_model") if fast else effective("groq_model")
    response = await client.chat.completions.create(
        model=model,
        max_tokens=max_tokens,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    return response.choices[0].message.content or ""


async def _anthropic_complete(system: str, user: str, max_tokens: int) -> str:
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    response = await client.messages.create(
        model=effective("anthropic_model"),
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return "".join(
        block.text for block in response.content if block.type == "text"
    )


async def _openai_complete(system: str, user: str, max_tokens: int) -> str:
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    response = await client.chat.completions.create(
        model=effective("openai_model"),
        max_tokens=max_tokens,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    return response.choices[0].message.content or ""
