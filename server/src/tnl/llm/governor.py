"""The AI governor: every language-model call of the application goes through it.

In front of a backend it keeps a response cache, a per-backend daily cap (calls and items),
an allowed-hours window for scheduled calls, and a pause after a usage limit. It also holds
the owner's billing gate: no Claude call is made until the owner has confirmed how its cost
is billed (``Settings.claude_billing_confirmed``). Nothing is retried here or by the caller.

Every outcome writes one ``llm_calls`` row. Rows of status ``cached`` or ``refused`` are
history only: they do not count toward the day's calls or items, every call actually sent does.
The day is the local calendar day; ``local_tz`` (default: the system's) says what local is.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from datetime import time as day_time
from functools import partial
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tnl import events
from tnl.clock import utcnow
from tnl.config import Settings
from tnl.db import Database, run_db
from tnl.db.models import LlmBackendState, LlmCache, LlmCall
from tnl.llm.base import (
    LLMBackend,
    LLMError,
    LLMLimitError,
    LLMOutputError,
    LLMResult,
    LLMTimeoutError,
    LLMUnavailableError,
)

CLAUDE_BILLING_REASON = "the owner has not confirmed how the reported cost is billed"
_NOT_COUNTED = ("cached", "refused")


@dataclass(frozen=True)
class Cap:
    daily_calls: int | None
    daily_items: int | None
    hours: tuple[int, int] | None  # local hours, start inclusive, end exclusive; may wrap midnight
    scheduled_allowed: bool
    enabled: bool = True


def caps_from_settings(settings: Settings) -> dict[str, Cap]:
    return {
        "ollama": Cap(None, None, None, True),
        "codex": Cap(
            settings.codex_daily_calls, settings.codex_daily_items, settings.codex_hours, True
        ),
        "claude": Cap(
            settings.claude_daily_calls,
            settings.claude_daily_items,
            None,
            True,
            enabled=settings.claude_billing_confirmed,
        ),
        "agy": Cap(None, None, None, False),
    }


class GovernorRefusal(Exception):
    """The call was not made. ``retry_at`` says when it may be, when that is known."""

    def __init__(self, reason: str, retry_at: datetime | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry_at = retry_at


@dataclass(frozen=True)
class BackendStatus:
    backend: str
    calls_today: int
    items_today: int
    cap: Cap
    paused_until: datetime | None
    manual_resume: bool
    reason: str | None


def cache_key(
    backend: str,
    model: str | None,
    prompt_version: str,
    schema: dict[str, Any],
    system: str,
    prompt: str,
) -> str:
    """SHA-256 over the backend, model, prompt version, canonical schema, system and prompt."""
    canonical = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    parts = [backend, model or "", prompt_version, canonical, system, prompt]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


_STATUS_OF: tuple[tuple[type[BaseException], str], ...] = (
    (LLMLimitError, "limit"),
    (LLMTimeoutError, "timeout"),
    (LLMOutputError, "output"),
    (LLMUnavailableError, "unavailable"),
    (LLMError, "unavailable"),
)


def _failure_status(exc: BaseException) -> str:
    for kind, status in _STATUS_OF:
        if isinstance(exc, kind):
            return status
    return "unavailable"


class Governor:
    def __init__(
        self,
        db: Database,
        caps: Mapping[str, Cap],
        *,
        clock: Callable[[], datetime] = utcnow,
        local_tz: tzinfo | None = None,
    ) -> None:
        self._db = db
        self._caps = dict(caps)
        self._clock = clock
        self._tz = local_tz
        self._locks: dict[str, asyncio.Lock] = {}

    async def call(
        self,
        backend: LLMBackend,
        *,
        purpose: str,
        prompt_version: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        items: int,
        model: str | None = None,
        timeout_s: float = 300.0,
        scheduled: bool = True,
    ) -> LLMResult:
        """Run one call through the cache, the gates and the caps.

        Raises :class:`GovernorRefusal` when the call is not made. A backend error is
        re-raised after it has been recorded; a limit error also pauses the backend.
        """
        name = backend.name
        key = cache_key(name, model, prompt_version, schema, system, prompt)
        meta = _Meta(name, model, purpose, prompt_version, key, items)

        hit = await run_db(lambda: self._cache_hit(meta))
        if hit is not None:
            return hit
        # One call at a time per backend: the cap check and the call are one step, or two
        # concurrent calls could both pass a cap that only one fits under.
        async with self._locks.setdefault(name, asyncio.Lock()):
            hit = await run_db(lambda: self._cache_hit(meta))  # another call may have filled it
            if hit is not None:
                return hit
            refusal = await run_db(lambda: self._admit(meta, scheduled=scheduled))
            if refusal is not None:
                raise refusal
            started_at = self._clock()
            began = time.monotonic()
            try:
                result = await backend.complete_json(
                    system=system, prompt=prompt, schema=schema, model=model, timeout_s=timeout_s
                )
            except BaseException as exc:
                latency = time.monotonic() - began
                await run_db(partial(self._record_failure, meta, exc, started_at, latency))
                raise
            await run_db(partial(self._record_success, meta, result, started_at))
            return result

    def resume(self, backend: str) -> None:
        """Lift a pause by hand: a timed one before its time, or one that waits for the owner."""
        with self._db.write() as s:
            row = s.get(LlmBackendState, backend)
            if row is not None:
                row.paused_until = None
                row.pause_reason = None
                row.manual_resume = False

    def status(self) -> list[BackendStatus]:
        now = self._clock()
        out: list[BackendStatus] = []
        with self._db.read() as s:
            for name, cap in self._caps.items():
                calls, items = self._used_today(s, name, now)
                paused_until, manual, reason = self._pause_of(s, name, now)
                if reason is None and not cap.enabled:
                    reason = _disabled_reason(name)
                out.append(BackendStatus(name, calls, items, cap, paused_until, manual, reason))
        return out

    # -- time ----------------------------------------------------------------------------

    def _local(self, now: datetime) -> datetime:
        return now.astimezone(self._tz)

    def _utc_of_local(self, naive_local: datetime) -> datetime:
        """The UTC instant of a naive local time (``astimezone`` of a naive value reads the
        system's local time, DST included)."""
        if self._tz is None:
            return naive_local.astimezone(UTC)
        return naive_local.replace(tzinfo=self._tz).astimezone(UTC)

    def _day_bounds(self, now: datetime) -> tuple[datetime, datetime]:
        today = self._local(now).date()
        return self._midnight(today), self._midnight(today + timedelta(days=1))

    def _midnight(self, day: date) -> datetime:
        return self._utc_of_local(datetime.combine(day, day_time()))

    def _next_window_start(self, now: datetime, start_hour: int) -> datetime:
        today = self._local(now).date()
        candidate = self._utc_of_local(datetime.combine(today, day_time(start_hour)))
        if candidate <= now:
            candidate = self._utc_of_local(
                datetime.combine(today + timedelta(days=1), day_time(start_hour))
            )
        return candidate

    def _in_hours(self, now: datetime, hours: tuple[int, int]) -> bool:
        start, end = hours
        hour = self._local(now).hour
        if start <= end:
            return start <= hour < end
        return hour >= start or hour < end

    # -- database steps (run off the event loop) -----------------------------------------

    def _used_today(self, s: Session, backend: str, now: datetime) -> tuple[int, int]:
        start, end = self._day_bounds(now)
        calls, items = s.execute(
            select(func.count(LlmCall.id), func.coalesce(func.sum(LlmCall.items), 0)).where(
                LlmCall.backend == backend,
                LlmCall.started_at >= start,
                LlmCall.started_at < end,
                LlmCall.status.not_in(_NOT_COUNTED),
            )
        ).one()
        return int(calls), int(items)

    def _pause_of(
        self, s: Session, backend: str, now: datetime
    ) -> tuple[datetime | None, bool, str | None]:
        """(paused_until, waits for the owner, why) of a backend that is paused now."""
        row = s.get(LlmBackendState, backend)
        if row is None:
            return None, False, None
        if row.manual_resume:
            return None, True, row.pause_reason or "paused until the owner resumes it"
        if row.paused_until is not None and row.paused_until > now:
            return row.paused_until, False, row.pause_reason or "paused after a usage limit"
        return None, False, None

    def _cache_hit(self, meta: _Meta) -> LLMResult | None:
        now = self._clock()
        with self._db.write() as s:
            entry = s.get(LlmCache, meta.key)
            if entry is None:
                return None
            result = LLMResult(**entry.response)
            s.add(
                LlmCall(
                    backend=meta.backend,
                    model=result.model,
                    purpose=meta.purpose,
                    prompt_version=meta.prompt_version,
                    cache_key=meta.key,
                    items=meta.items,
                    status="cached",
                    latency_s=0.0,
                    input_tokens=None,
                    output_tokens=None,
                    error=None,
                    started_at=now,
                    reset_at=None,
                )
            )
            return result

    def _admit(self, meta: _Meta, *, scheduled: bool) -> GovernorRefusal | None:
        now = self._clock()
        with self._db.write() as s:
            refusal = self._refusal(s, meta, now, scheduled)
            if refusal is not None:
                s.add(self._row(meta, "refused", now, error=refusal.reason))
            return refusal

    def _refusal(
        self, s: Session, meta: _Meta, now: datetime, scheduled: bool
    ) -> GovernorRefusal | None:
        name = meta.backend
        cap = self._caps.get(name)
        paused_until, manual, why = self._pause_of(s, name, now)
        if manual:
            return GovernorRefusal(f"{name} is paused until the owner resumes it: {why}")
        if paused_until is not None:
            return GovernorRefusal(
                f"{name} is paused until {paused_until.isoformat()}: {why}", paused_until
            )
        if cap is None:
            return GovernorRefusal(f"{name} has no entry in the governor's caps")
        if not cap.enabled:
            return GovernorRefusal(_disabled_reason(name))
        if scheduled and not cap.scheduled_allowed:
            return GovernorRefusal(f"{name} is never run on a schedule")
        if scheduled and cap.hours is not None and not self._in_hours(now, cap.hours):
            start, end = cap.hours
            return GovernorRefusal(
                f"{name} runs on a schedule only from {start:02d}:00 to {end:02d}:00 local time",
                self._next_window_start(now, start),
            )
        calls, items = self._used_today(s, name, now)
        midnight = self._day_bounds(now)[1]
        if cap.daily_calls is not None and calls + 1 > cap.daily_calls:
            return GovernorRefusal(
                f"{name} has used its {cap.daily_calls} calls for today", midnight
            )
        if cap.daily_items is not None and items + meta.items > cap.daily_items:
            return GovernorRefusal(
                f"{name} would pass its {cap.daily_items} items for today "
                f"({items} used, {meta.items} asked)",
                midnight,
            )
        return None

    def _row(
        self,
        meta: _Meta,
        status: str,
        started_at: datetime,
        *,
        model: str | None = None,
        latency_s: float = 0.0,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error: str | None = None,
        reset_at: datetime | None = None,
    ) -> LlmCall:
        return LlmCall(
            backend=meta.backend,
            model=model if model is not None else (meta.model or ""),
            purpose=meta.purpose,
            prompt_version=meta.prompt_version,
            cache_key=meta.key,
            items=meta.items,
            status=status,
            latency_s=latency_s,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            error=error,
            started_at=started_at,
            reset_at=reset_at,
        )

    def _record_success(self, meta: _Meta, result: LLMResult, started_at: datetime) -> None:
        with self._db.write() as s:
            row = self._row(
                meta,
                "ok",
                started_at,
                model=result.model,
                latency_s=result.latency_s,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )
            s.add(row)
            s.flush()
            if s.get(LlmCache, meta.key) is None:
                s.add(
                    LlmCache(
                        key=meta.key,
                        response={
                            "data": result.data,
                            "backend": result.backend,
                            "model": result.model,
                            "latency_s": result.latency_s,
                            "input_tokens": result.input_tokens,
                            "output_tokens": result.output_tokens,
                            "raw": result.raw,
                        },
                        llm_call_id=row.id,
                        created_at=started_at,
                    )
                )

    def _record_failure(
        self, meta: _Meta, exc: BaseException, started_at: datetime, latency_s: float
    ) -> None:
        reset_at: datetime | None = None
        if isinstance(exc, LLMLimitError) and exc.reset_at is not None:
            reset_at = self._reset_to_utc(exc.reset_at)
        with self._db.write() as s:
            s.add(
                self._row(
                    meta,
                    _failure_status(exc),
                    started_at,
                    latency_s=latency_s,
                    error=f"{type(exc).__name__}: {exc}"[:500],
                    reset_at=reset_at,
                )
            )
            if isinstance(exc, LLMLimitError):
                self._pause(s, meta.backend, str(exc)[:300], reset_at, started_at)

    def _reset_to_utc(self, reset_at: datetime) -> datetime:
        """Adapters give the reset time as naive local time; an aware one is only converted."""
        if reset_at.tzinfo is not None:
            return reset_at.astimezone(UTC)
        return self._utc_of_local(reset_at)

    def _pause(
        self,
        s: Session,
        backend: str,
        reason: str,
        reset_at: datetime | None,
        now: datetime,
    ) -> None:
        # A reset time that is already past carries no usable wait: the owner resumes it.
        until = reset_at if reset_at is not None and reset_at > now else None
        row = s.get(LlmBackendState, backend)
        if row is None:
            row = LlmBackendState(backend=backend)
            s.add(row)
        row.paused_until = until
        row.pause_reason = reason
        row.manual_resume = until is None
        events.emit(
            s,
            "llm.paused",
            {
                "backend": backend,
                "paused_until": until.isoformat() if until is not None else None,
                "manual_resume": until is None,
                "reason": reason,
            },
            now=now,
        )


@dataclass(frozen=True)
class _Meta:
    backend: str
    model: str | None
    purpose: str
    prompt_version: str
    key: str
    items: int


def _disabled_reason(backend: str) -> str:
    if backend == "claude":
        return CLAUDE_BILLING_REASON
    return f"{backend} is not enabled"
