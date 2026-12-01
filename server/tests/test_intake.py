"""run_source: pages, transactions, the cap, failures and the run record."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from tests.conftest import NOW
from tnl import cli, ingest, intake, queue
from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.connectors.base import SourceError, convert_rows
from tnl.db import Database
from tnl.db.migrate import upgrade
from tnl.db.models import (
    Event,
    HttpCache,
    Item,
    ItemSource,
    RejectedRecord,
    Source,
    SourceRun,
    WorkJob,
)
from tnl.fetch.client import BudgetExhaustedError, Fetcher
from tnl.ingest import Page, RawRecord, Rejected
from tnl.intake import close_orphaned_runs, make_handlers, run_source, settle_inline
from tnl.runtime import build_runtime, instance_lock
from tnl.worker import RetryLater, Worker

Hook = Callable[[], None]


def _rec(n: int, title: str | None = None) -> RawRecord:
    return RawRecord(
        external_id=f"r-{n}",
        kind="note",
        url=f"https://example.org/r/{n}",
        title=f"Record {n}" if title is None else title,
        raw={"n": n},
    )


def _to_record(raw: Mapping[str, Any]) -> RawRecord:
    return _rec(int(raw["n"]))


@dataclass
class Scripted:
    """Yields its script: a Page is yielded, an exception raised, a hook called."""

    script: list[Page | BaseException | Hook] = field(default_factory=list)
    name: str = "fake"
    snapshot: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list)
    asked: int = 0

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        return _to_record(raw)

    async def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: Any,
        settings: Settings,
    ) -> AsyncIterator[Page]:
        self.calls.append({"cursor": cursor, "resume": resume, "config": dict(config)})
        for step in self.script:
            if isinstance(step, BaseException):
                raise step
            if callable(step):
                step()
                continue
            self.asked += 1
            yield step


@dataclass
class Paging:
    """A window of ``total`` pages that goes on from ``resume`` and sets the cursor at its end."""

    total: int
    per_page: int = 2
    name: str = "fake"
    snapshot: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list)

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        return _to_record(raw)

    async def pages(self, *, cursor: Any, resume: Any, **_: Any) -> AsyncIterator[Page]:
        self.calls.append({"cursor": cursor, "resume": resume})
        k = int(resume["k"]) if resume else 0
        while k < self.total:
            last = k == self.total - 1
            yield Page(
                records=[_rec(k * self.per_page + i) for i in range(self.per_page)],
                resume=None if last else {"k": k + 1},
                cursor={"done": True} if last else None,
            )
            k += 1


@pytest.fixture
async def fetcher() -> AsyncIterator[Fetcher]:
    built = Fetcher(transport=httpx.MockTransport(lambda request: httpx.Response(599)))
    yield built
    await built.aclose()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")


def _install(monkeypatch: pytest.MonkeyPatch, connector: Any) -> Any:
    monkeypatch.setitem(CONNECTORS, connector.name, connector)
    return connector


def _source(db: Database, key: str = "s", **fields: Any) -> Source:
    values: dict[str, Any] = {
        "key": key,
        "name": key,
        "role": "technology",
        "connector": "fake",
        "config": {},
        "state": "active",
        "interval_s": 3600,
        "created_at": NOW,
        "hosts": ["example.org"],
    }
    values.update(fields)
    with db.write() as s:
        row = Source(**values)
        s.add(row)
    return row


def _stored(db: Database, key: str = "s") -> Source:
    with db.read() as s:
        row = s.scalars(select(Source).where(Source.key == key)).one()
        s.expunge(row)  # the read's rollback would expire it
        return row


def _runs(db: Database) -> list[SourceRun]:
    with db.read() as s:
        rows = list(s.scalars(select(SourceRun).order_by(SourceRun.id)))
        s.expunge_all()
        return rows


def _count(db: Database, model: Any) -> int:
    with db.read() as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)


async def _run(
    db: Database, fetcher: Fetcher, settings: Settings, key: str = "s", **options: Any
) -> SourceRun:
    return await run_source(db, fetcher, settings, key, clock=lambda: NOW, **options)


async def test_run_stores_each_page_with_its_cursor_resume_and_validators(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_between: list[tuple[Any, Any, int]] = []

    def look() -> None:  # runs when the connector is asked for page 2: page 1 has committed
        src = _stored(db)
        seen_between.append((src.cursor, src.resume, _count(db, Item)))

    _install(
        monkeypatch,
        Scripted(
            [
                Page(
                    records=[_rec(1), _rec(2)],
                    resume={"p": 1},
                    validators=(("https://example.org/list?page=1", "e1", None),),
                    available=4,
                ),
                look,
                Page(records=[_rec(3), _rec(4)], cursor={"done": 1}),
            ]
        ),
    )
    _source(db, cursor={"done": 0})
    run = await _run(db, fetcher, settings)

    assert seen_between == [({"done": 0}, {"p": 1}, 2)]
    assert (run.outcome, run.complete, run.error) == ("ok", True, None)
    assert (run.pages, run.records_seen, run.items_new, run.items_seen_again) == (2, 4, 4, 0)
    assert run.available == 4
    assert run.window_from == json.dumps({"done": 0})
    assert run.window_to == NOW
    assert run.finished_at == NOW
    src = _stored(db)
    assert (src.cursor, src.resume) == ({"done": 1}, None)
    assert (src.consecutive_failures, src.last_success_at) == (0, NOW)
    with db.read() as s:
        cache = s.get(HttpCache, "https://example.org/list?page=1")
        assert cache is not None and cache.etag == "e1"
    assert [(r.id, r.outcome) for r in _runs(db)] == [(run.id, "ok")]


async def test_source_error_fails_run_and_keeps_cursor(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, Scripted([Page(records=[_rec(1)], resume={"p": 1}), SourceError("bad")]))
    _source(db, cursor={"c": 0})
    with pytest.raises(SourceError, match="bad"):
        await _run(db, fetcher, settings)
    [run] = _runs(db)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("failed", False, 1, 1)
    assert run.error is not None and "bad" in run.error
    src = _stored(db)
    assert (src.cursor, src.resume) == ({"c": 0}, {"p": 1})
    assert src.consecutive_failures == 1
    assert src.last_error is not None and "bad" in src.last_error
    assert src.last_error_at == NOW
    assert src.last_success_at is None


async def test_next_run_continues_from_resume(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _install(
        monkeypatch, Scripted([Page(records=[_rec(1)], resume={"p": 1}), SourceError("bad")])
    )
    _source(db, cursor={"c": 0})
    with pytest.raises(SourceError):
        await _run(db, fetcher, settings)
    second = _install(monkeypatch, Scripted([Page(records=[_rec(2)], cursor={"c": 1})]))
    run = await _run(db, fetcher, settings)
    assert first.calls[0]["resume"] is None
    assert second.calls == [{"cursor": {"c": 0}, "resume": {"p": 1}, "config": {}}]
    assert run.outcome == "ok"
    src = _stored(db)
    assert (src.cursor, src.resume, src.consecutive_failures) == ({"c": 1}, None, 0)


async def test_window_longer_than_the_page_cap_finishes_over_several_runs(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    connector = _install(monkeypatch, Paging(total=120))
    _source(db)
    for _ in range(2):
        with pytest.raises(RetryLater) as deferred:
            await _run(db, fetcher, settings, max_pages=50)
        assert deferred.value.delay_s == 0
    last = await _run(db, fetcher, settings, max_pages=50)

    runs = _runs(db)
    assert [(r.outcome, r.complete, r.pages) for r in runs] == [
        ("partial", False, 50),
        ("partial", False, 50),
        ("ok", True, 20),
    ]
    assert last.outcome == "ok"
    assert [c["resume"] for c in connector.calls] == [None, {"k": 50}, {"k": 100}]
    assert sum(r.items_new for r in runs) == 240
    assert sum(r.items_seen_again for r in runs) == 0
    assert _count(db, Item) == 240
    assert _count(db, ItemSource) == 240
    src = _stored(db)
    assert (src.cursor, src.resume) == ({"done": True}, None)


async def test_page_cap_from_the_source_config_wins(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, Paging(total=5))
    _source(db, config={"max_pages": 2})
    with pytest.raises(RetryLater):
        await _run(db, fetcher, settings, max_pages=50)
    assert _runs(db)[0].pages == 2


async def test_page_cap_without_any_movement_is_a_failed_run(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages: list[Page | BaseException | Hook] = [Page(records=[_rec(n)]) for n in range(5)]
    _install(monkeypatch, Scripted(pages))
    _source(db, cursor={"c": 0})
    with pytest.raises(SourceError, match="3 pages") as failed:
        await _run(db, fetcher, settings, max_pages=3)
    [run] = _runs(db)
    assert (run.outcome, run.complete, run.pages) == ("failed", False, 3)
    assert run.error is not None and "3 pages" in run.error
    assert str(failed.value) in run.error
    src = _stored(db)
    assert src.consecutive_failures == 1
    assert (src.cursor, src.resume) == ({"c": 0}, None)


async def test_exactly_cap_pages_is_a_complete_run(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    connector = _install(monkeypatch, Paging(total=3))
    _source(db)
    run = await _run(db, fetcher, settings, max_pages=3)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 3, 6)
    assert len(connector.calls) == 1


async def test_zero_records_with_no_error_is_ok_and_says_zero(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, Scripted([Page()]))
    _source(db)
    run = await _run(db, fetcher, settings)
    assert (run.outcome, run.complete, run.pages, run.records_seen, run.items_new) == (
        "ok",
        True,
        1,
        0,
        0,
    )
    with db.read() as s:
        finished = s.scalars(select(Event.data).where(Event.type == "source.run.finished")).one()
    assert finished["items_new"] == 0
    assert finished["outcome"] == "ok"


async def test_budget_exhausted_is_partial_and_deferred_after_storing_the_page_in_hand(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    budget = BudgetExhaustedError("the hourly budget is used up", url="https://x", retry_in_s=120)
    _install(monkeypatch, Scripted([Page(records=[_rec(1)], resume={"p": 1}), budget]))
    _source(db)
    with pytest.raises(RetryLater) as deferred:
        await _run(db, fetcher, settings)
    assert deferred.value.delay_s == 120
    [run] = _runs(db)
    assert (run.outcome, run.complete, run.items_new) == ("partial", False, 1)
    assert run.error is not None and "budget" in run.error
    src = _stored(db)
    assert (src.resume, src.consecutive_failures, src.last_success_at) == ({"p": 1}, 0, None)
    assert _count(db, Item) == 1


async def test_unexpected_exception_closes_the_run_as_failed(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, Scripted([KeyError("items")]))
    _source(db)
    with pytest.raises(KeyError):
        await _run(db, fetcher, settings)
    [run] = _runs(db)
    assert (run.outcome, run.complete) == ("failed", False)
    assert run.error == "KeyError: 'items'"
    assert _stored(db).consecutive_failures == 1


async def test_all_rows_rejected_keeps_them_fails_the_run_and_moves_nothing(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = Page(
        records=[_rec(9, title=" ")],
        rejected=[Rejected("KeyError: 'title'", {"n": 1}), Rejected("KeyError: 'title'", {"n": 2})],
        cursor={"c": 9},
        resume={"p": 3},
        validators=(("https://example.org/list", "e", None),),
    )
    _install(monkeypatch, Scripted([page]))
    _source(db, cursor={"c": 0}, resume={"p": 2})
    with pytest.raises(SourceError, match="rejected"):
        await _run(db, fetcher, settings)
    [run] = _runs(db)
    assert (run.outcome, run.complete, run.rejected, run.items_new) == ("failed", False, 3, 0)
    assert _count(db, RejectedRecord) == 3
    assert _count(db, HttpCache) == 0
    src = _stored(db)
    assert (src.cursor, src.resume, src.consecutive_failures) == ({"c": 0}, {"p": 2}, 1)


async def test_some_rows_rejected_is_a_partial_run(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = Page(records=[_rec(1)], rejected=[Rejected("bad row", {"n": "x"})], cursor={"c": 1})
    _install(monkeypatch, Scripted([page]))
    _source(db)
    run = await _run(db, fetcher, settings)
    assert (run.outcome, run.complete, run.rejected, run.items_new) == ("partial", True, 1, 1)
    src = _stored(db)
    assert (src.cursor, src.consecutive_failures, src.last_success_at) == ({"c": 1}, 0, NOW)
    # The same rejected row again is not new, so the next run is ok.
    _install(monkeypatch, Scripted([page]))
    again = await _run(db, fetcher, settings)
    assert (again.outcome, again.rejected) == ("ok", 0)


async def test_warnings_make_a_partial_run_and_are_joined(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages: list[Page | BaseException | Hook] = [
        Page(records=[_rec(1)], warnings=("repo a/x: HTTP 404",), resume={"p": 1}),
        Page(warnings=("repo b/y: HTTP 410",), cursor={"c": 1}),
    ]
    _install(monkeypatch, Scripted(pages))
    _source(db)
    run = await _run(db, fetcher, settings)
    assert (run.outcome, run.complete) == ("partial", True)
    assert run.error == "repo a/x: HTTP 404; repo b/y: HTTP 410"


async def test_a_deferral_or_a_page_cap_keeps_the_warnings_collected_before_it(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Final review finding 18: a run closed by a deferral or the page cap showed only that
    # reason; the 404 of a repository read earlier in the run was lost.
    budget = BudgetExhaustedError("the hourly budget is used up", url="https://x", retry_in_s=120)
    warned = Page(records=[_rec(1)], warnings=("repo a/x: HTTP 404",), resume={"p": 1})
    _install(monkeypatch, Scripted([warned, budget]))
    _source(db)
    with pytest.raises(RetryLater):
        await _run(db, fetcher, settings)
    error = _runs(db)[-1].error or ""
    assert "budget" in error and "repo a/x: HTTP 404" in error

    again = Page(records=[_rec(1)], warnings=("repo a/x: HTTP 404",), resume={"p": 3})
    _install(monkeypatch, Scripted([again, Page(records=[_rec(2)], resume={"p": 4})]))
    with pytest.raises(RetryLater):
        await _run(db, fetcher, settings, max_pages=1)
    error = _runs(db)[-1].error or ""
    assert "page cap" in error and "repo a/x: HTTP 404" in error


async def test_a_run_that_ends_with_a_resume_is_not_complete(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Re-review, new Important: a window sent back to offset 0 ends the run by itself, with a
    # resume and no cursor. Coverage did not move: the run is not a success.
    restart = Page(
        records=[_rec(1)], warnings=("total fell; read again from offset 0",), resume={"p": 0}
    )
    _install(monkeypatch, Scripted([restart]))
    _source(db)
    run = await _run(db, fetcher, settings)
    assert (run.outcome, run.complete) == ("partial", False)
    src = _stored(db)
    assert (src.resume, src.last_success_at, src.consecutive_failures) == ({"p": 0}, None, 0)


async def test_owner_pause_stops_the_run_at_the_next_page(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def pause() -> None:
        with db.write() as s:
            row = s.scalars(select(Source).where(Source.key == "s")).one()
            row.owner_state = "paused"
            row.state = "paused"

    connector = _install(
        monkeypatch,
        Scripted([pause, Page(records=[_rec(1)], resume={"p": 1}), Page(records=[_rec(2)])]),
    )
    _source(db)
    run = await _run(db, fetcher, settings)
    assert connector.asked == 1
    assert (run.outcome, run.complete, run.error, run.pages) == ("partial", False, "paused", 1)
    src = _stored(db)
    assert (src.resume, src.consecutive_failures, src.last_success_at) == ({"p": 1}, 0, None)


async def test_run_on_a_blocked_source_calls_nothing(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never() -> None:
        pytest.fail("the connector of a blocked source was called")

    connector = _install(monkeypatch, Scripted([never]))
    _source(db, state="blocked", state_reason="HTTP 403", consecutive_failures=2)
    run = await _run(db, fetcher, settings)
    assert connector.calls == []
    assert (run.outcome, run.complete, run.error) == ("failed", False, "not runnable: blocked")
    assert run.finished_at == NOW
    assert _stored(db).consecutive_failures == 2
    with db.read() as s:
        types = [e.type for e in s.scalars(select(Event).order_by(Event.id))]
    assert types == ["source.run.finished"]


async def test_five_failures_do_not_disable_the_source(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _source(db)
    for _ in range(5):
        _install(monkeypatch, Scripted([SourceError("down")]))
        with pytest.raises(SourceError):
            await _run(db, fetcher, settings)
    src = _stored(db)
    assert (src.state, src.consecutive_failures) == ("active", 5)
    assert [r.outcome for r in _runs(db)] == ["failed"] * 5


async def test_run_emits_started_and_finished_events(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, Scripted([Page(records=[_rec(1)])]))
    _source(db)
    run = await _run(db, fetcher, settings)
    with db.read() as s:
        rows = [(e.type, e.data) for e in s.scalars(select(Event).order_by(Event.id))]
    assert [t for t, _ in rows] == ["source.run.started", "items.stored", "source.run.finished"]
    assert rows[0][1] == {"source": "s", "run_id": run.id}
    finished = rows[2][1]
    assert finished["run_id"] == run.id
    assert finished["source"] == "s"
    assert (finished["outcome"], finished["complete"], finished["items_new"]) == ("ok", True, 1)


async def test_error_text_never_holds_a_key_or_the_contact_address(
    db: Database, fetcher: Fetcher, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret = Settings(data_dir=tmp_path, contact_email="owner@example.org", sam_key="SAMKEY123")
    message = "GET https://api.example/x?api_key=SAMKEY123&mail=owner@example.org failed"
    _install(monkeypatch, Scripted([SourceError(message)]))
    _source(db)
    with pytest.raises(SourceError):
        await _run(db, fetcher, secret)
    [run] = _runs(db)
    src = _stored(db)
    for text in (run.error, src.last_error):
        assert text is not None
        assert "SAMKEY123" not in text
        assert "owner@example.org" not in text


async def test_all_records_failing_in_the_store_fail_the_run_and_hold_the_position(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def faulty(self: Any, c: Any) -> None:
        raise RuntimeError("injected")

    monkeypatch.setattr(ingest._Writer, "store", faulty)
    page = Page(
        records=[_rec(1), _rec(2)],
        cursor={"c": 9},
        resume=None,
        validators=(("https://example.org/list", "e", None),),
    )
    _install(monkeypatch, Scripted([page]))
    _source(db, cursor={"c": 0}, resume={"p": 2})
    with pytest.raises(SourceError, match="no record of page 1 could be stored"):
        await _run(db, fetcher, settings)
    [run] = _runs(db)
    assert (run.outcome, run.complete, run.rejected, run.items_new) == ("failed", False, 2, 0)
    assert _count(db, RejectedRecord) == 2
    assert _count(db, HttpCache) == 0
    src = _stored(db)
    assert (src.cursor, src.resume, src.consecutive_failures) == ({"c": 0}, {"p": 2}, 1)
    # The same rows again (none of them new) still fail the run: nothing moves.
    _install(monkeypatch, Scripted([page]))
    with pytest.raises(SourceError):
        await _run(db, fetcher, settings)
    assert (_stored(db).cursor, _runs(db)[-1].outcome) == ({"c": 0}, "failed")


@pytest.mark.parametrize("cap", ["bad", 0, -1, True, 2.5])
async def test_a_bad_page_cap_closes_the_run_as_failed(
    db: Database,
    fetcher: Fetcher,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    cap: Any,
) -> None:
    connector = _install(monkeypatch, Scripted([Page(records=[_rec(1)])]))
    _source(db, config={"max_pages": cap})
    with pytest.raises(SourceError, match="max_pages"):
        await _run(db, fetcher, settings)
    [run] = _runs(db)
    assert (run.outcome, run.complete) == ("failed", False)
    assert connector.calls == []
    assert _stored(db).consecutive_failures == 1


async def test_a_pause_committed_after_the_page_write_stops_before_the_next_page(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = intake._store

    def store_then_pause(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        with db.write() as s:  # the owner's pause commits right after the page
            row = s.scalars(select(Source).where(Source.key == "s")).one()
            row.owner_state = "paused"
            row.state = "paused"
        return result

    monkeypatch.setattr(intake, "_store", store_then_pause)
    connector = _install(
        monkeypatch,
        Scripted([Page(records=[_rec(1)], resume={"p": 1}), Page(records=[_rec(2)])]),
    )
    _source(db)
    run = await _run(db, fetcher, settings)
    assert connector.asked == 1
    assert (run.outcome, run.complete, run.error, run.pages) == ("partial", False, "paused", 1)
    assert _stored(db).resume == {"p": 1}


async def test_a_queued_failure_holds_no_key_or_contact_address(
    db: Database,
    fetcher: Fetcher,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = Settings(data_dir=tmp_path, contact_email="owner@example.org", sam_key="SAMKEY123")
    message = "GET https://api.example/x?k=SAMKEY123&mail=owner@example.org failed"
    _install(monkeypatch, Scripted([SourceError(message)]))
    _source(db)
    with db.write() as s:
        queue.enqueue(s, "source.fetch", {"source_key": "s"}, now=NOW - timedelta(seconds=1))
    worker = Worker(db, make_handlers(db, fetcher, secret), clock=lambda: NOW)
    with caplog.at_level(logging.DEBUG):
        assert await worker.run_until_idle() == 1
    with db.read() as s:
        job = s.execute(select(WorkJob.state, WorkJob.attempts, WorkJob.last_error)).one()
    assert (job.state, job.attempts) == ("queued", 1)
    assert job.last_error is not None and "failed" in job.last_error
    logged = caplog.text
    for text in (job.last_error, logged, _runs(db)[0].error, _stored(db).last_error):
        assert text is not None
        assert "SAMKEY123" not in text
        assert "owner@example.org" not in text


async def test_a_queued_deferral_keeps_its_delay_and_holds_no_secret(
    db: Database,
    fetcher: Fetcher,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = Settings(data_dir=tmp_path, contact_email="owner@example.org", sam_key="SAMKEY123")
    budget = BudgetExhaustedError(
        "quota for SAMKEY123 / owner@example.org is spent", url="https://x", retry_in_s=600
    )
    _install(monkeypatch, Scripted([budget]))
    _source(db)
    with db.write() as s:
        queue.enqueue(s, "source.fetch", {"source_key": "s"}, now=NOW - timedelta(seconds=1))
    worker = Worker(db, make_handlers(db, fetcher, secret), clock=lambda: NOW)
    with caplog.at_level(logging.DEBUG):
        assert await worker.run_until_idle() == 1
    with db.read() as s:
        job = s.execute(
            select(
                WorkJob.state,
                WorkJob.attempts,
                WorkJob.deferrals,
                WorkJob.run_after,
                WorkJob.last_error,
            )
        ).one()
    assert (job.state, job.attempts, job.deferrals) == ("queued", 0, 1)
    assert job.run_after == NOW + timedelta(seconds=600)
    for text in (job.last_error, caplog.text):
        assert text is not None
        assert "SAMKEY123" not in text
        assert "owner@example.org" not in text


async def test_rejection_reasons_of_a_run_hold_no_secret(
    db: Database, fetcher: Fetcher, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret = Settings(data_dir=tmp_path, contact_email="owner@example.org", sam_key="SAMKEY123")
    page = Page(
        records=[_rec(1)],
        rejected=[Rejected("bad row for owner@example.org with SAMKEY123", {"n": "x"})],
    )
    _install(monkeypatch, Scripted([page, Page(rejected=[Rejected("SAMKEY123", {"n": "y"})])]))
    _source(db)
    with pytest.raises(SourceError):
        await _run(db, fetcher, secret)
    with db.read() as s:
        reasons = list(s.scalars(select(RejectedRecord.reason)))
    assert len(reasons) == 2
    for reason in reasons:
        assert "SAMKEY123" not in reason
        assert "owner@example.org" not in reason


async def test_source_fetch_job_runs_the_source(
    db: Database, fetcher: Fetcher, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(monkeypatch, Scripted([Page(records=[_rec(1)], cursor={"c": 1})]))
    _source(db)
    with db.write() as s:
        queue.enqueue(s, "source.fetch", {"source_key": "s"}, now=NOW - timedelta(seconds=1))

    async def embed_stub(job: Any, control: Any) -> None:
        return None

    handlers = {**make_handlers(db, fetcher, settings), "embed.missing": embed_stub}
    worker = Worker(db, handlers, clock=lambda: NOW)
    # The run stored a new item, so it also queued the embedding job: two jobs, both done.
    assert await worker.run_until_idle() == 2
    [run] = _runs(db)
    assert run.outcome == "ok"
    assert run.job_id is not None
    with db.read() as s:
        states = dict(s.execute(select(WorkJob.kind, WorkJob.state)).all())
    assert states == {"source.fetch": "done", "embed.missing": "done"}


def test_orphaned_running_rows_are_closed_by_recover(tmp_path: Path) -> None:
    runtime = build_runtime(Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db"))
    try:
        source = _source(runtime.db)
        with runtime.db.write() as s:
            for outcome in ("running", "ok"):
                s.add(
                    SourceRun(
                        source_id=source.id,
                        started_at=NOW,
                        outcome=outcome,
                        pages=1,
                        records_seen=1,
                        items_new=1,
                        items_seen_again=0,
                        versions=0,
                        rejected=0,
                        complete=None if outcome == "running" else True,
                    )
                )
        runtime.recover()
        runs = _runs(runtime.db)
        with runtime.db.read() as s:
            finished = s.scalars(
                select(Event.data).where(Event.type == "source.run.finished")
            ).all()
    finally:
        runtime.db.dispose()
    assert [(r.outcome, r.error, r.complete) for r in runs] == [
        ("failed", "interrupted", False),
        ("ok", None, True),
    ]
    assert runs[0].finished_at is not None
    assert [data["run_id"] for data in finished] == [runs[0].id]


def test_close_orphaned_runs_counts(db: Database) -> None:
    source = _source(db)
    with db.write() as s:
        s.add(
            SourceRun(
                source_id=source.id,
                started_at=NOW,
                outcome="running",
                pages=0,
                records_seen=0,
                items_new=0,
                items_seen_again=0,
                versions=0,
                rejected=0,
            )
        )
    with db.write() as s:
        assert close_orphaned_runs(s, now=NOW) == 1
    with db.write() as s:
        assert close_orphaned_runs(s, now=NOW) == 0


def test_convert_rows_rejects_one_bad_row_and_keeps_the_rest() -> None:
    rows = [{"n": 1}, {"m": 2}, {"n": 3}]
    records, rejected = convert_rows(rows, _to_record)
    assert [r.external_id for r in records] == ["r-1", "r-3"]
    assert len(rejected) == 1
    assert rejected[0].raw == {"m": 2}
    assert rejected[0].reason == "KeyError: 'n'"


# --- the inline loop and the CLI ---------------------------------------------------------


def _done(outcome: str) -> SourceRun:
    return SourceRun(
        outcome=outcome, pages=1, items_new=2, items_seen_again=0, versions=0, rejected=0
    )


async def test_inline_loop_reruns_short_deferrals_and_stops_on_long_ones() -> None:
    script: Iterator[BaseException | str] = iter(
        [RetryLater(0, "cap"), RetryLater(5, "budget"), "ok"]
    )
    slept: list[float] = []

    async def once() -> SourceRun:
        step = next(script)
        if isinstance(step, BaseException):
            raise step
        return _done(step)

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    assert await settle_inline(once, sleep=sleep, now=lambda: NOW) == 0
    assert slept == [0, 5]

    async def long_wait() -> SourceRun:
        raise RetryLater(3600, "budget")

    assert await settle_inline(long_wait, sleep=sleep, now=lambda: NOW) == 0

    async def failing() -> SourceRun:
        raise SourceError("down")

    assert await settle_inline(failing, sleep=sleep, now=lambda: NOW) == 1

    async def not_runnable() -> SourceRun:
        return _done("failed")

    assert await settle_inline(not_runnable, sleep=sleep, now=lambda: NOW) == 1


def _fresh(tmp_path: Path) -> Path:
    path = tmp_path / "tnl.db"
    db = Database(path)
    upgrade(db)
    db.dispose()
    return path


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI settings come from tmp_path: never the owner's config.toml or server/var."""
    monkeypatch.setenv("TNL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("TNL_SELFTEST", raising=False)


@pytest.mark.usefixtures("isolated")
def test_sources_sync_list_and_enqueue_take_no_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _fresh(tmp_path)
    args = ["--db", str(path)]
    with instance_lock(path):  # a server runs
        assert cli.main(["sources", "sync", *args]) == 0
        assert cli.main(["sources", "list", *args]) == 0
        assert cli.main(["sources", "run", "openreview", *args]) == 0
        assert cli.main(["sources", "run", "openreview", *args]) == 0
        assert cli.main(["sources", "run", "no_such_source", *args]) == 1
    out = capsys.readouterr().out
    assert "openreview" in out and "blocked" in out and "HTTP 403 without a token" in out
    assert "sam_gov" in out and "needs_key" in out
    db = Database(path)
    try:
        with db.read() as s:
            jobs = s.execute(select(WorkJob.kind, WorkJob.payload, WorkJob.dedupe_key)).all()
    finally:
        db.dispose()
    assert [tuple(j) for j in jobs] == [
        ("source.fetch", {"source_key": "openreview"}, "schedule:source:openreview")
    ]


@pytest.mark.usefixtures("isolated")
def test_sources_list_does_not_migrate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "tnl.db"
    assert cli.main(["sources", "list", "--db", str(path)]) == 1
    assert cli.main(["sources", "run", "arxiv", "--db", str(path)]) == 1
    assert not path.exists()
    assert "tnl db upgrade" in capsys.readouterr().out


@pytest.mark.usefixtures("isolated")
def test_inline_run_exits_3_while_another_instance_holds_the_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "tnl.db"
    with instance_lock(path):
        assert cli.main(["sources", "run", "arxiv", "--inline", "--db", str(path)]) == 3
    assert "tnl.db.lock" in capsys.readouterr().err
    assert not path.exists()


@pytest.mark.usefixtures("isolated")
def test_inline_run_of_a_source_that_is_not_runnable_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "tnl.db"
    assert cli.main(["sources", "run", "openreview", "--inline", "--db", str(path)]) == 1
    assert "not runnable: blocked" in capsys.readouterr().out
