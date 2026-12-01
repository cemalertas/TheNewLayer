"""The governor: cache, pause on limit, caps and the billing gate. Fake backends only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import select

from tnl import events
from tnl.config import Settings
from tnl.db import Database
from tnl.db.models import LlmBackendState, LlmCache, LlmCall
from tnl.llm.base import (
    LLMLimitError,
    LLMOutputError,
    LLMResult,
    LLMTimeoutError,
    LLMUnavailableError,
)
from tnl.llm.governor import Cap, Governor, GovernorRefusal, caps_from_settings

from .conftest import SCHEMA

LOCAL = timezone(timedelta(hours=2))  # the owner's "local time" in these tests
# 03:00 local on 2026-12-01: inside Codex's window (01:00 to 07:00).
NIGHT = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)
# 14:00 local: outside it.
NOON = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


class FakeBackend:
    """Answers {"ok": true} (or raises what it was told to) and counts its calls."""

    def __init__(self, name: str, *, error: Exception | None = None) -> None:
        self.name = name
        self.error = error
        self.calls = 0

    async def complete_json(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        model: str | None = None,
        timeout_s: float = 300.0,
    ) -> LLMResult:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return LLMResult(
            data={"ok": True},
            backend=self.name,
            model=model or "fake-model",
            latency_s=0.25,
            input_tokens=11,
            output_tokens=7,
            raw='{"ok": true}',
        )


def governor(db: Database, clock: Clock, settings: Settings | None = None) -> Governor:
    return Governor(db, caps_from_settings(settings or Settings()), clock=clock, local_tz=LOCAL)


async def ask(
    gov: Governor,
    backend: FakeBackend,
    *,
    prompt: str = "p",
    items: int = 1,
    prompt_version: str = "v1",
    scheduled: bool = True,
) -> LLMResult:
    return await gov.call(
        backend,
        purpose="test",
        prompt_version=prompt_version,
        system="sys",
        prompt=prompt,
        schema=SCHEMA,
        items=items,
        scheduled=scheduled,
    )


def rows(db: Database) -> list[LlmCall]:
    with db.read() as s:
        found = list(s.scalars(select(LlmCall).order_by(LlmCall.id)))
        s.expunge_all()  # the rollback at the end of the session would expire them
        return found


def statuses(db: Database) -> list[str]:
    return [r.status for r in rows(db)]


def state(db: Database, backend: str) -> LlmBackendState | None:
    with db.read() as s:
        row = s.get(LlmBackendState, backend)
        s.expunge_all()
        return row


def event_types(db: Database) -> list[str]:
    with db.read() as s:
        return [e.type for e in events.read_since(s, 0)]


async def test_cache_hit_makes_no_second_call(db: Database) -> None:
    gov = governor(db, Clock(NOON))
    backend = FakeBackend("ollama")
    first = await ask(gov, backend)
    second = await ask(gov, backend)
    assert backend.calls == 1
    assert second == first
    assert statuses(db) == ["ok", "cached"]
    cached = rows(db)[1]
    assert cached.cache_key == rows(db)[0].cache_key
    with db.read() as s:
        [entry] = s.scalars(select(LlmCache)).all()
        assert entry.key == cached.cache_key
        assert entry.llm_call_id == rows(db)[0].id


async def test_changed_prompt_version_misses_the_cache(db: Database) -> None:
    gov = governor(db, Clock(NOON))
    backend = FakeBackend("ollama")
    await ask(gov, backend, prompt_version="v1")
    await ask(gov, backend, prompt_version="v2")
    await ask(gov, backend, prompt_version="v2", prompt="other")
    assert backend.calls == 3
    assert statuses(db) == ["ok", "ok", "ok"]
    assert len({r.cache_key for r in rows(db)}) == 3


async def test_every_claude_call_is_refused_until_billing_is_confirmed(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    backend = FakeBackend("claude")
    for scheduled in (True, False):
        with pytest.raises(GovernorRefusal) as refusal:
            await ask(gov, backend, scheduled=scheduled)
        assert "not confirmed how the reported cost is billed" in refusal.value.reason
    assert backend.calls == 0
    assert statuses(db) == ["refused", "refused"]
    assert caps_from_settings(Settings())["claude"].enabled is False
    assert caps_from_settings(Settings(claude_billing_confirmed=True))["claude"].enabled is True


async def test_naive_local_reset_time_is_stored_as_aware_utc(db: Database) -> None:
    gov = governor(db, Clock(NOON))
    backend = FakeBackend("codex", error=LLMLimitError("limit", datetime(2026, 12, 1, 18, 30)))
    with pytest.raises(LLMLimitError):
        await ask(gov, backend, scheduled=False)
    row = state(db, "codex")
    assert row is not None
    assert row.paused_until == datetime(2026, 12, 1, 16, 30, tzinfo=UTC)
    assert row.paused_until.utcoffset() == timedelta(0)
    assert row.manual_resume is False
    assert rows(db)[0].reset_at == datetime(2026, 12, 1, 16, 30, tzinfo=UTC)


async def test_confirmed_claude_is_capped_at_six_calls_and_sixty_items(db: Database) -> None:
    gov = governor(db, Clock(NIGHT), Settings(claude_billing_confirmed=True))
    backend = FakeBackend("claude")
    for n in range(5):
        await ask(gov, backend, prompt=f"p{n}", items=10)
    with pytest.raises(GovernorRefusal) as too_many_items:  # 50 + 11 > 60
        await ask(gov, backend, prompt="big", items=11)
    assert "items" in too_many_items.value.reason
    await ask(gov, backend, prompt="sixth", items=10)  # 60 items, 6 calls
    with pytest.raises(GovernorRefusal) as too_many_calls:
        await ask(gov, backend, prompt="seventh", items=1)
    assert "calls" in too_many_calls.value.reason
    assert backend.calls == 6


async def test_codex_outside_its_hours_is_refused_with_retry_at(db: Database) -> None:
    clock = Clock(NOON)  # 14:00 local
    gov = governor(db, clock)
    backend = FakeBackend("codex")
    with pytest.raises(GovernorRefusal) as late:
        await ask(gov, backend)
    assert late.value.retry_at == datetime(2026, 12, 1, 23, 0, tzinfo=UTC)  # 01:00 local, next day
    clock.now = datetime(2026, 11, 30, 22, 30, tzinfo=UTC)  # 00:30 local
    with pytest.raises(GovernorRefusal) as early:
        await ask(gov, backend)
    assert early.value.retry_at == datetime(2026, 11, 30, 23, 0, tzinfo=UTC)  # 01:00 local, today
    clock.now = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)  # 07:00 local: the end is exclusive
    with pytest.raises(GovernorRefusal):
        await ask(gov, backend)
    clock.now = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)  # 01:00 local: the start is inclusive
    await ask(gov, backend)
    assert backend.calls == 1


async def test_codex_sixth_call_of_the_day_is_refused(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    backend = FakeBackend("codex")
    for n in range(5):
        await ask(gov, backend, prompt=f"p{n}")
    with pytest.raises(GovernorRefusal) as refusal:
        await ask(gov, backend, prompt="p5")
    assert refusal.value.retry_at == datetime(2026, 12, 1, 22, 0, tzinfo=UTC)  # local midnight
    assert backend.calls == 5


async def test_item_cap_counts_items_not_calls(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    backend = FakeBackend("codex")
    await ask(gov, backend, prompt="a", items=30)
    with pytest.raises(GovernorRefusal) as refusal:
        await ask(gov, backend, prompt="b", items=30)
    assert "items" in refusal.value.reason
    await ask(gov, backend, prompt="c", items=20)  # 50 items: exactly the cap
    assert backend.calls == 2


async def test_limit_error_pauses_until_reset_and_is_not_retried(db: Database) -> None:
    clock = Clock(NIGHT)
    gov = governor(db, clock)
    backend = FakeBackend("codex", error=LLMLimitError("hit it", datetime(2026, 12, 1, 5, 0)))
    with pytest.raises(LLMLimitError):
        await ask(gov, backend)
    assert backend.calls == 1  # not retried
    assert statuses(db) == ["limit"]
    assert event_types(db) == ["llm.paused"]
    reset = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)  # 05:00 local
    with pytest.raises(GovernorRefusal) as refusal:
        await ask(gov, backend, prompt="again")
    assert refusal.value.retry_at == reset
    assert backend.calls == 1
    clock.now = reset
    backend.error = None
    await ask(gov, backend, prompt="after")
    assert backend.calls == 2
    assert statuses(db) == ["limit", "refused", "ok"]


async def test_limit_without_a_time_needs_manual_resume(db: Database) -> None:
    clock = Clock(NIGHT)
    gov = governor(db, clock)
    backend = FakeBackend("codex", error=LLMLimitError("hit it"))
    with pytest.raises(LLMLimitError):
        await ask(gov, backend)
    row = state(db, "codex")
    assert row is not None and row.manual_resume is True and row.paused_until is None
    assert row.pause_reason is not None
    clock.advance(days=3)
    with pytest.raises(GovernorRefusal) as refusal:
        await ask(gov, backend, scheduled=False)
    assert refusal.value.retry_at is None
    assert [s.manual_resume for s in gov.status() if s.backend == "codex"] == [True]
    gov.resume("codex")
    backend.error = None
    clock.now = NIGHT + timedelta(days=3)
    await ask(gov, backend)
    assert backend.calls == 2
    row = state(db, "codex")
    assert row is not None and row.manual_resume is False and row.paused_until is None


async def test_paused_backend_refuses_owner_calls_too(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    backend = FakeBackend("codex", error=LLMLimitError("hit it", datetime(2026, 12, 1, 5, 0)))
    with pytest.raises(LLMLimitError):
        await ask(gov, backend)
    with pytest.raises(GovernorRefusal):
        await ask(gov, backend, scheduled=False)
    assert backend.calls == 1


async def test_owner_call_skips_hours_but_not_caps(db: Database) -> None:
    gov = governor(db, Clock(NOON))  # outside Codex's hours
    backend = FakeBackend("codex")
    with pytest.raises(GovernorRefusal):
        await ask(gov, backend, prompt="scheduled")
    for n in range(5):
        await ask(gov, backend, prompt=f"owner{n}", scheduled=False)
    with pytest.raises(GovernorRefusal) as refusal:
        await ask(gov, backend, prompt="owner5", scheduled=False)
    assert "calls" in refusal.value.reason
    assert backend.calls == 5


async def test_agy_is_never_scheduled(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    backend = FakeBackend("agy")
    with pytest.raises(GovernorRefusal):
        await ask(gov, backend)
    await ask(gov, backend, scheduled=False)
    assert backend.calls == 1
    assert statuses(db) == ["refused", "ok"]


async def test_every_outcome_writes_one_llm_calls_row(db: Database) -> None:
    clock = Clock(NIGHT)
    gov = governor(db, clock)
    ok = FakeBackend("ollama")
    await ask(gov, ok)  # ok
    await ask(gov, ok)  # cached
    with pytest.raises(GovernorRefusal):
        await ask(gov, FakeBackend("claude"))  # refused
    for error in (LLMUnavailableError("down"), LLMOutputError("bad"), LLMTimeoutError("slow")):
        with pytest.raises(type(error)):
            await ask(gov, FakeBackend("ollama", error=error), prompt=type(error).__name__)
    with pytest.raises(LLMLimitError):
        await ask(gov, FakeBackend("codex", error=LLMLimitError("limit")))
    assert statuses(db) == [
        "ok",
        "cached",
        "refused",
        "unavailable",
        "output",
        "timeout",
        "limit",
    ]
    first = rows(db)[0]
    assert (first.backend, first.model, first.purpose, first.prompt_version) == (
        "ollama",
        "fake-model",
        "test",
        "v1",
    )
    assert (first.items, first.latency_s, first.input_tokens, first.output_tokens) == (
        1,
        0.25,
        11,
        7,
    )
    assert first.started_at == NIGHT and first.error is None
    unavailable = rows(db)[3]
    assert unavailable.error is not None and "down" in unavailable.error
    refused = rows(db)[2]
    assert refused.error is not None and "billed" in refused.error


async def test_cached_and_refused_rows_do_not_count_toward_the_caps(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    backend = FakeBackend("codex")
    for _ in range(10):
        await ask(gov, backend, items=30)  # one call, nine cache hits
    [status] = [s for s in gov.status() if s.backend == "codex"]
    assert (status.calls_today, status.items_today) == (1, 30)
    with pytest.raises(GovernorRefusal):
        await ask(gov, backend, prompt="other", items=30)  # refused: 60 > 50
    await ask(gov, backend, prompt="fits", items=20)
    [status] = [s for s in gov.status() if s.backend == "codex"]
    assert (status.calls_today, status.items_today) == (2, 50)


async def test_caps_reset_at_local_midnight(db: Database) -> None:
    clock = Clock(datetime(2026, 12, 1, 21, 30, tzinfo=UTC))  # 23:30 local, but scheduled=False
    gov = governor(db, clock)
    backend = FakeBackend("codex")
    for n in range(5):
        await ask(gov, backend, prompt=f"p{n}", scheduled=False)
    with pytest.raises(GovernorRefusal) as refusal:
        await ask(gov, backend, prompt="p5", scheduled=False)
    assert refusal.value.retry_at == datetime(2026, 12, 1, 22, 0, tzinfo=UTC)
    clock.now = datetime(2026, 12, 1, 22, 0, tzinfo=UTC)  # 00:00 local, next day
    await ask(gov, backend, prompt="p5", scheduled=False)
    assert backend.calls == 6


async def test_unknown_backend_is_refused(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    backend = FakeBackend("mystery")
    with pytest.raises(GovernorRefusal):
        await ask(gov, backend)
    assert backend.calls == 0
    assert statuses(db) == ["refused"]


async def test_status_reports_caps_counts_and_pause(db: Database) -> None:
    gov = governor(db, Clock(NIGHT))
    await ask(gov, FakeBackend("ollama"))
    with pytest.raises(LLMLimitError):
        await ask(
            gov, FakeBackend("codex", error=LLMLimitError("hit", datetime(2026, 12, 1, 5, 0)))
        )
    by_name = {s.backend: s for s in gov.status()}
    assert set(by_name) == {"ollama", "codex", "claude", "agy"}
    assert by_name["ollama"].calls_today == 1 and by_name["ollama"].cap.daily_calls is None
    assert by_name["codex"].calls_today == 1
    assert by_name["codex"].paused_until == datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
    assert by_name["codex"].reason is not None
    assert by_name["claude"].cap.enabled is False and by_name["claude"].reason is not None
    assert by_name["agy"].cap.scheduled_allowed is False


def test_caps_from_settings_follows_the_settings() -> None:
    caps = caps_from_settings(
        Settings(codex_daily_calls=2, codex_daily_items=9, codex_hours=(3, 5))
    )
    assert caps["ollama"] == Cap(None, None, None, True)
    assert caps["codex"] == Cap(2, 9, (3, 5), True)
    assert caps["claude"] == Cap(6, 60, None, True, enabled=False)
    assert caps["agy"] == Cap(None, None, None, False)


async def test_a_wrapping_window_spans_midnight(db: Database) -> None:
    clock = Clock(datetime(2026, 12, 1, 20, 0, tzinfo=UTC))  # 22:00 local
    caps = {"codex": Cap(5, 50, (22, 4), True)}
    gov = Governor(db, caps, clock=clock, local_tz=LOCAL)
    backend = FakeBackend("codex")
    await ask(gov, backend)
    clock.now = datetime(2026, 12, 1, 22, 30, tzinfo=UTC)  # 00:30 local
    await ask(gov, backend, prompt="b")
    clock.now = datetime(2026, 12, 2, 4, 0, tzinfo=UTC)  # 06:00 local
    with pytest.raises(GovernorRefusal) as refusal:
        await ask(gov, backend, prompt="c")
    assert refusal.value.retry_at == datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
