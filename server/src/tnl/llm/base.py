"""Shared contract for every AI backend: one call in, schema-valid JSON out."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

import jsonschema


@dataclass(frozen=True)
class LLMResult:
    data: Any  # parsed JSON, validated against the schema
    backend: str  # "ollama" | "claude" | "codex" | "agy"
    model: str
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    raw: str


class LLMError(Exception):
    """Base class for backend failures."""


class LLMUnavailableError(LLMError):
    """The backend cannot be used now: CLI missing, not signed in, server down."""


class LLMOutputError(LLMError):
    """The backend answered, but not with JSON that fits the schema."""


class LLMTimeoutError(LLMError):
    """The call did not finish in time."""


class LLMLimitError(LLMError):
    """A usage or rate limit was hit. ``reset_at`` is local time, when the message gave one."""

    def __init__(self, message: str, reset_at: datetime | None = None) -> None:
        super().__init__(message)
        self.reset_at = reset_at


class LLMBackend(Protocol):
    name: str

    async def complete_json(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        model: str | None = None,
        timeout_s: float = 300.0,
    ) -> LLMResult: ...


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def extract_json(text: str) -> Any:
    """Pull one JSON value out of model or CLI output.

    Accepts raw JSON, a fenced block, or JSON with text around it. Raises
    :class:`LLMOutputError` when nothing parses; never returns a partial value.
    """
    cleaned = _ANSI.sub("", text or "").strip()
    if not cleaned:
        raise LLMOutputError("empty output")

    candidates = [cleaned]
    candidates += [m.group(1) for m in _FENCE.finditer(cleaned)]
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = cleaned.find(opener), cleaned.rfind(closer)
        if start != -1 and end > start:
            candidates.append(cleaned[start : end + 1])

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise LLMOutputError(f"no JSON found in output: {cleaned[:200]!r}")


def validate(data: Any, schema: dict[str, Any]) -> None:
    try:
        jsonschema.validate(data, schema)
    except jsonschema.ValidationError as exc:
        raise LLMOutputError(f"output does not match the schema: {exc.message}") from exc


_LIMIT = re.compile(r"usage limit|rate limit|quota|too many requests", re.IGNORECASE)


def looks_like_limit(text: str) -> bool:
    """True when failure text describes a usage or rate limit.

    Call this on error text only. A successful answer may mention these words.
    """
    return bool(_LIMIT.search(text or ""))


_MONTHS = {
    name: number
    for number, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}
_DATED = re.compile(
    r"try again at\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4}),?\s+"
    r"(\d{1,2}):(\d{2})\s*([AaPp][Mm])"
)
_TIME_ONLY = re.compile(r"try again at\s+(\d{1,2}):(\d{2})\s*([AaPp][Mm])")


def _to_24h(hour: int, meridiem: str) -> int:
    hour %= 12
    return hour + 12 if meridiem.lower() == "pm" else hour


def parse_reset_time(text: str, now: datetime) -> datetime | None:
    """Read the reset time out of a limit message. ``None`` when the wording is unknown."""
    dated = _DATED.search(text or "")
    if dated:
        month = _MONTHS.get(dated.group(1).lower())
        if month is not None:
            return datetime(
                int(dated.group(3)),
                month,
                int(dated.group(2)),
                _to_24h(int(dated.group(4)), dated.group(6)),
                int(dated.group(5)),
            )
    timed = _TIME_ONLY.search(text or "")
    if timed:
        candidate = now.replace(
            hour=_to_24h(int(timed.group(1)), timed.group(3)),
            minute=int(timed.group(2)),
            second=0,
            microsecond=0,
        )
        return candidate if candidate > now else candidate + timedelta(days=1)
    return None


def raise_for_failure(backend: str, text: str, now: datetime | None = None) -> None:
    """Turn a failed call's text into the right exception. Always raises."""
    detail = _ANSI.sub("", text or "").strip() or "no error text"
    if looks_like_limit(detail):
        raise LLMLimitError(
            f"{backend}: {detail[:300]}", parse_reset_time(detail, now or datetime.now())
        )
    raise LLMUnavailableError(f"{backend}: {detail[:300]}")
