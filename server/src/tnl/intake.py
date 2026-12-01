"""Running a source: ``run_source``, its job handler and schedules, and ``tnl sources``.

A run opens a ``source_runs`` row, asks the connector for pages and stores each page in its
own transaction (records, rejected rows, cursor, resume and validators together). A run that
stops for any reason goes on from the saved ``resume`` next time. Every run is closed with
an outcome; one cut off by the process ending is closed by :func:`close_orphaned_runs` at
the next start. The rules are numbered as in the plan (Task 7, ``run_source`` rules 1 to 10).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tnl import cli, events, queue
from tnl.clock import utcnow
from tnl.config import Settings, load_settings
from tnl.connectors import CONNECTORS, Connector, SourceError
from tnl.db import Database, run_db
from tnl.db.models import ItemSource, RejectedRecord, Source, SourceRun
from tnl.embed import JOB_KIND as EMBED_JOB_KIND
from tnl.fetch.client import BudgetExhaustedError, Fetcher, redact
from tnl.ingest import (
    Page,
    StoreResult,
    rejects_every_row,
    replay_rejected,
    store_page,
    store_rejected_only,
)
from tnl.queue import Job
from tnl.registry import RUNNABLE_STATES, is_runnable, load_registry, sync_registry
from tnl.scheduler import ScheduleSpec, dedupe_key, sync_schedules
from tnl.sqlite_guard import UnsafeSQLiteError
from tnl.worker import EXIT_LOCKED, Handler, JobControl, RetryLater

if TYPE_CHECKING:  # tnl.runtime imports this module
    from tnl.runtime import Runtime

log = logging.getLogger(__name__)

JOB_KIND = "source.fetch"
DEFAULT_MAX_PAGES = 50
# A deferral this short is waited out by `tnl sources run KEY --inline` (rule 10).
INLINE_WAIT_S = 5.0
MAX_ERROR_CHARS = 4000
_SECRET_SETTINGS = (
    "contact_email",
    "github_token",
    "stackexchange_key",
    "sam_key",
    "regulations_key",
    "uspto_key",
    "epo_key",
    "nexar_key",
)


def secrets_of(settings: Settings) -> tuple[str, ...]:
    """The configured keys and the contact address: values no stored or logged text holds."""
    values = (getattr(settings, name, None) for name in _SECRET_SETTINGS)
    return tuple(v for v in values if isinstance(v, str) and v)


def scrub(text: str, settings: Settings) -> str:
    """``text`` without secret query values, any configured key or the contact address."""
    out = redact(text)
    for secret in secrets_of(settings):
        out = out.replace(secret, "***")
    return out if len(out) <= MAX_ERROR_CHARS else out[: MAX_ERROR_CHARS - 1] + "…"


class SourceRunError(Exception):
    """A failed source run as the job queue sees it: the scrubbed text of the real error.

    The worker logs and stores a handler's error message, so the original exception (which
    may name a key or the contact address) never reaches it.
    """


def _page_cap(config: Mapping[str, Any], default: int) -> int:
    value = config.get("max_pages", default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SourceError(f"max_pages must be a positive whole number, not {value!r}")
    return value


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def source_schedules(s: Session) -> list[ScheduleSpec]:
    """One schedule per runnable source: key ``source:<key>``, job kind ``source.fetch``."""
    rows = s.scalars(select(Source).where(Source.state.in_(RUNNABLE_STATES)).order_by(Source.key))
    return [
        ScheduleSpec(
            key=f"source:{row.key}",
            job_kind=JOB_KIND,
            payload={"source_key": row.key},
            interval_s=row.interval_s,
        )
        for row in rows
    ]


def _finished(s: Session, run: SourceRun, source_key: str, *, now: datetime) -> None:
    data = {
        "source": source_key,
        "run_id": run.id,
        "outcome": run.outcome,
        "complete": run.complete,
        "pages": run.pages,
        "items_new": run.items_new,
        "items_seen_again": run.items_seen_again,
        "versions": run.versions,
        "rejected": run.rejected,
        "error": run.error,
    }
    events.emit(s, "source.run.finished", data, now=now)


def close_orphaned_runs(s: Session, *, now: datetime) -> int:
    """Close every run still ``running`` (its process ended): failed, error "interrupted".

    Call it only under the instance lock, before any run starts. Never commits.
    """
    rows = s.execute(
        select(SourceRun, Source.key)
        .join(Source, Source.id == SourceRun.source_id)
        .where(SourceRun.outcome == "running")
        .order_by(SourceRun.id)
    ).all()
    for run, key in rows:
        run.outcome = "failed"
        run.error = "interrupted"
        run.complete = False
        run.finished_at = now
        s.flush()
        _finished(s, run, key, now=now)
    return len(rows)


# --- run_source ------------------------------------------------------------------------------


@dataclass
class _Run:
    """What the coroutine keeps of a run between its transactions."""

    run_id: int
    source_id: int
    key: str
    cursor: Any
    resume: Any
    secrets: tuple[str, ...] = ()
    warnings: list[str] = field(default_factory=list)
    stored: int = 0  # pages stored by this run
    rejected: int = 0  # rejected rows this run stored for the first time (A9)


def _new_run(source: Source, *, job_id: int | None, now: datetime) -> SourceRun:
    return SourceRun(
        source_id=source.id,
        job_id=job_id,
        started_at=now,
        finished_at=None,
        outcome="running",
        pages=0,
        records_seen=0,
        items_new=0,
        items_seen_again=0,
        versions=0,
        rejected=0,
        available=None,
        window_from=None if source.cursor is None else json.dumps(source.cursor, sort_keys=True),
        window_to=now,
        error=None,
        complete=None,
    )


def _open(
    db: Database, source_key: str, job_id: int | None, now: datetime
) -> tuple[SourceRun, Source | None, Connector | None]:
    """Rules 1 and 2. A source that cannot run gets a closed, failed row and no connector."""
    with db.write() as s:
        source = s.scalars(select(Source).where(Source.key == source_key)).one_or_none()
        if source is None:
            raise LookupError(f"no source {source_key!r}: run `tnl sources sync`")
        run = _new_run(source, job_id=job_id, now=now)
        connector = CONNECTORS.get(source.connector)
        if not is_runnable(source) or connector is None:
            run.outcome = "failed"
            run.complete = False
            run.finished_at = now
            run.error = (
                f"not runnable: {source.state}"
                if not is_runnable(source)
                else f"not runnable: connector {source.connector} not built"
            )
            s.add(run)
            s.flush()
            _finished(s, run, source.key, now=now)  # consecutive_failures stays (E57)
            return run, None, None
        s.add(run)
        s.flush()
        events.emit(s, "source.run.started", {"source": source.key, "run_id": run.id}, now=now)
        return run, source, connector


def _close(
    db: Database,
    state: _Run,
    settings: Settings,
    *,
    outcome: str,
    complete: bool,
    error: str | None,
    failure: bool,
    now: datetime,
) -> SourceRun:
    """Close the run; a complete run resets the failures, a failure counts one (A11)."""
    text = None if error is None else scrub(error, settings)
    with db.write() as s:
        run = s.get(SourceRun, state.run_id)
        source = s.get(Source, state.source_id)
        assert run is not None and source is not None
        run.outcome = outcome
        run.complete = complete
        run.error = text
        run.finished_at = now
        if complete:
            source.consecutive_failures = 0
            source.last_success_at = now
        if failure:
            source.consecutive_failures += 1
            source.last_error = text
            source.last_error_at = now
        s.flush()
        _finished(s, run, state.key, now=now)
        if run.items_new:
            # The schedule's dedupe key: one embed job is ever active, however many runs end.
            queue.enqueue(s, EMBED_JOB_KIND, {}, now=now, dedupe_key=dedupe_key(EMBED_JOB_KIND))
    return run


def _store(
    db: Database, state: _Run, page: Page, *, job_id: int | None, now: datetime
) -> StoreResult:
    """Rule 3: store one page with the run's counters, in one transaction.

    A page none of whose records could be stored is ``held``: its rejected rows are kept and
    counted, nothing else of it is written, and it does not count as a stored page.
    """
    with db.write() as s:
        source = s.get(Source, state.source_id)
        run = s.get(SourceRun, state.run_id)
        assert source is not None and run is not None
        result = store_page(
            s,
            source,
            page,
            now=now,
            job_id=job_id,
            run_id=state.run_id,
            secrets=state.secrets,
        )
        run.pages += 0 if result.held else 1
        run.records_seen += len(page.records) + len(page.rejected)
        run.items_new += result.new
        run.items_seen_again += result.seen_again
        run.versions += result.versions
        run.rejected += result.rejected
        if page.available is not None:
            run.available = page.available
        s.flush()
        state.cursor, state.resume = source.cursor, source.resume
        state.rejected += result.rejected
        return result


def _state_now(db: Database, source_id: int) -> str:
    """Rule 5: the source's state, read after the page committed, before the next page."""
    with db.read() as s:
        state = s.scalar(select(Source.state).where(Source.id == source_id))
    return "retired" if state is None else state


def _store_rejected(db: Database, state: _Run, page: Page, *, now: datetime) -> int:
    """Rule 4: keep the rows of a page that has nothing else; nothing moves."""
    with db.write() as s:
        source = s.get(Source, state.source_id)
        run = s.get(SourceRun, state.run_id)
        assert source is not None and run is not None
        stored = store_rejected_only(
            s, source, page, now=now, run_id=state.run_id, secrets=state.secrets
        )
        run.records_seen += len(page.records) + len(page.rejected)
        run.rejected += stored
        state.rejected += stored
        return stored


async def run_source(
    db: Database,
    fetcher: Fetcher,
    settings: Settings,
    source_key: str,
    *,
    job: Job | None = None,
    ctl: JobControl | None = None,
    clock: Callable[[], datetime] = utcnow,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> SourceRun:
    """Run one source from its cursor and resume; returns the closed run.

    Raises ``RetryLater`` after a request budget ran out or the page cap was met with
    progress, and re-raises any other exception after closing the run as failed. A
    ``BaseException`` (a cancel) is not caught: the next start closes that run.
    """
    job_id = job.id if job is not None else None
    run, source, connector = await run_db(lambda: _open(db, source_key, job_id, clock()))
    if source is None or connector is None:
        return run
    state = _Run(
        run_id=run.id,
        source_id=source.id,
        key=source.key,
        cursor=source.cursor,
        resume=source.resume,
        secrets=secrets_of(settings),
    )
    start = (source.cursor, source.resume)

    async def close(**kwargs: Any) -> SourceRun:
        return await run_db(lambda: _close(db, state, settings, now=clock(), **kwargs))

    def with_warnings(reason: str) -> str:
        """A run closed early by a deferral, the cap or a pause keeps what its pages said
        before (final review, finding 18): the reason first, then those warnings."""
        return "; ".join([reason, *state.warnings])

    try:
        # Inside the try: a bad config closes the run as failed instead of leaving it running.
        config = dict(source.config or {})
        cap = _page_cap(config, max_pages)
        ending = await _drive(
            db,
            connector.pages(
                config=config,
                cursor=source.cursor,
                resume=source.resume,
                fetcher=fetcher,
                now=clock(),
                settings=settings,
            ),
            state,
            cap=cap,
            job_id=job_id,
            ctl=ctl,
            clock=clock,
        )
    except BudgetExhaustedError as exc:
        closing = with_warnings(_describe(exc))
        await close(outcome="partial", complete=False, error=closing, failure=False)
        raise RetryLater(exc.retry_in_s, scrub(f"{state.key}: {exc}", settings)) from exc
    except Exception as exc:
        await close(outcome="failed", complete=False, error=_describe(exc), failure=True)
        raise

    if ending == "paused":
        closing = with_warnings("paused")
        return await close(outcome="partial", complete=False, error=closing, failure=False)
    if ending.startswith("not runnable"):
        closing = with_warnings(ending)
        return await close(outcome="partial", complete=False, error=closing, failure=False)
    if ending == "cap":
        moved = (state.cursor, state.resume) != start
        if moved:
            reason = f"page cap of {cap} pages reached; the run goes on from its resume"
            closing = with_warnings(reason)
            await close(outcome="partial", complete=False, error=closing, failure=False)
            raise RetryLater(0, f"{state.key}: {reason}")
        stuck = SourceError(
            f"page cap of {cap} pages reached and neither the cursor nor the resume moved"
        )
        await close(outcome="failed", complete=False, error=_describe(stuck), failure=True)
        raise stuck

    # Rule 8: the run ended by itself.
    problems = list(state.warnings)
    if state.rejected:
        problems.append(f"{state.rejected} rows rejected")
    # A run whose last page left a resume did not read its window to the end (a window sent
    # back to offset 0, say): it moved no coverage and is not a success (re-review).
    finished = state.resume is None
    if not finished and not problems:
        problems.append("the run ended with its window unfinished; the next run goes on")
    outcome = "partial" if problems else "ok"
    error = "; ".join(problems) if problems else None
    return await close(outcome=outcome, complete=finished, error=error, failure=False)


async def _drive(
    db: Database,
    pages: AsyncIterator[Page],
    state: _Run,
    *,
    cap: int,
    job_id: int | None,
    ctl: JobControl | None,
    clock: Callable[[], datetime],
) -> str:
    """Store pages until the connector ends ("done"), the cap is met ("cap"), or the source
    may no longer run ("paused" or "not runnable: <state>"). Exceptions pass through."""
    try:
        while True:
            try:
                page = await anext(pages)
            except StopAsyncIteration:
                return "done"
            if state.stored >= cap:
                return "cap"  # there is one more page; it is read again from the resume
            if rejects_every_row(page):
                kept = await run_db(partial(_store_rejected, db, state, page, now=clock()))
                rows = len(page.records) + len(page.rejected)
                raise SourceError(
                    f"every row of page {state.stored + 1} was rejected ({rows} rows, "
                    f"{kept} new); they are kept in rejected_records and nothing moved"
                )
            store = partial(_store, db, state, page, job_id=job_id, now=clock())
            result = await run_db(store)
            if result.held:
                rows = len(page.records) + len(page.rejected)
                raise SourceError(
                    f"no record of page {state.stored + 1} could be stored ({rows} rows, "
                    f"{result.rejected} new rejected); they are kept in rejected_records and "
                    "nothing moved"
                )
            state.stored += 1
            state.warnings.extend(page.warnings)
            current = await run_db(partial(_state_now, db, state.source_id))
            if current not in RUNNABLE_STATES:
                return "paused" if current == "paused" else f"not runnable: {current}"
            if ctl is not None:
                await ctl.heartbeat()
    finally:
        close = getattr(pages, "aclose", None)
        if close is not None:
            await close()


def make_handlers(db: Database, fetcher: Fetcher, settings: Settings) -> dict[str, Handler]:
    """``{"source.fetch": ...}``; the job payload is ``{"source_key": str}``."""

    async def fetch(job: Job, control: JobControl) -> None:
        key = str(job.payload["source_key"])
        # The worker logs and stores the message of whatever is raised here: only scrubbed
        # text leaves. A deferral keeps its delay, so it still spends no attempt.
        try:
            await run_source(db, fetcher, settings, key, job=job, ctl=control)
        except RetryLater as deferred:
            raise RetryLater(deferred.delay_s, scrub(deferred.reason, settings)) from None
        except Exception as exc:
            raise SourceRunError(scrub(_describe(exc), settings)) from None

    return {JOB_KIND: fetch}


# --- tnl sources -----------------------------------------------------------------------------


def _summary(key: str, run: SourceRun) -> str:
    text = (
        f"{key}: {run.outcome}, {run.pages} pages, {run.items_new} new, "
        f"{run.items_seen_again} seen again, {run.versions} versions, {run.rejected} rejected"
    )
    return f"{text} ({run.error})" if run.error else text


async def settle_inline(
    once: Callable[[], Awaitable[SourceRun]],
    *,
    key: str = "source",
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    now: Callable[[], datetime] = utcnow,
    describe: Callable[[BaseException], str] = lambda exc: redact(_describe(exc)),
) -> int:
    """Rule 10: run again after a deferral of 5 s or less; exit 0 after a longer one (saying
    when the source may be tried again) or a run that ended, 1 after a failure."""
    while True:
        try:
            run = await once()
        except RetryLater as deferred:
            if deferred.delay_s <= INLINE_WAIT_S:
                print(f"going on: {deferred.reason}", flush=True)
                await sleep(deferred.delay_s)
                continue
            when = now() + timedelta(seconds=deferred.delay_s)
            print(f"deferred: {deferred.reason}")
            print(f"{key} may be tried again after {when:%Y-%m-%d %H:%M} UTC")
            return 0
        except Exception as exc:
            print(f"{key}: failed: {describe(exc)}")
            return 1
        print(_summary(key, run))
        return 0 if run.outcome in ("ok", "partial") else 1


def _configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="sources_command", required=True)
    sync = actions.add_parser("sync", help="write the registry file into the database")
    listing = actions.add_parser("list", help="every source with its state and counts")
    run = actions.add_parser(
        "run", help="enqueue a run for the server (or run it here with --inline)"
    )
    run.add_argument("key")
    run.add_argument(
        "--inline",
        action="store_true",
        help="run in this process under the instance lock, while no server runs",
    )
    replay = actions.add_parser(
        "replay-rejected", help="store the rejected rows the connector can read now"
    )
    replay.add_argument("key")
    for sub in (sync, listing, run, replay):
        sub.add_argument("--db", default=None, help="database file (default: settings)")


def _handle(namespace: argparse.Namespace) -> int:
    from pathlib import Path

    from tnl.runtime import SchemaNotCurrentError

    settings = load_settings()
    if namespace.db is not None:
        settings = replace(settings, db_path=Path(namespace.db))
    command = namespace.sources_command
    try:
        if command == "run" and namespace.inline:
            return _run_inline(settings, namespace.key)
        if command == "sync":
            return _sync(settings)
        if command == "list":
            return _list(settings)
        if command == "run":
            return _enqueue(settings, namespace.key)
        return _replay(settings, namespace.key)
    except SchemaNotCurrentError as exc:
        print(exc)
        return 1
    except UnsafeSQLiteError as exc:
        print(exc, file=sys.stderr)
        return 1


def _open_current(settings: Settings) -> Database:
    from tnl.runtime import open_current

    return open_current(settings.db_path)


def _sync(settings: Settings) -> int:
    """Takes no lock and does not migrate: it may run beside a server."""
    from tnl.runtime import wanted_schedules

    entries = load_registry()
    db = _open_current(settings)
    try:
        now = utcnow()
        with db.write() as s:
            sync_registry(s, entries, settings, now=now)
            sync_schedules(s, wanted_schedules(s), now=now)
    finally:
        db.dispose()
    print(f"{len(entries)} sources synced")
    return 0


def _list(settings: Settings) -> int:
    db = _open_current(settings)
    try:
        with db.read() as s:
            items = dict(
                s.execute(
                    select(ItemSource.source_id, func.count()).group_by(ItemSource.source_id)
                ).all()
            )
            open_rejected = dict(
                s.execute(
                    select(RejectedRecord.source_id, func.count())
                    .where(RejectedRecord.resolved_at.is_(None))
                    .group_by(RejectedRecord.source_id)
                ).all()
            )
            last_id = select(func.max(SourceRun.id)).group_by(SourceRun.source_id).scalar_subquery()
            last = {
                run.source_id: run
                for run in s.scalars(select(SourceRun).where(SourceRun.id.in_(last_id)))
            }
            sources = list(s.scalars(select(Source).order_by(Source.role, Source.key)))
            s.expunge_all()  # read() ends with a rollback, which would expire them
    finally:
        db.dispose()
    if not sources:
        print("no sources: run `tnl sources sync`")
        return 0
    for row in sources:
        run = last.get(row.id)
        last_text = "never run" if run is None else f"last {run.outcome}"
        if run is not None and run.finished_at is not None:
            last_text += f" {run.finished_at:%Y-%m-%d %H:%M} UTC"
        parts = [
            f"{row.key:<20}",
            f"{row.role:<10}",
            f"{row.state:<13}",
            f"items={items.get(row.id, 0):<7}",
            f"rejected={open_rejected.get(row.id, 0):<4}",
            f"failures={row.consecutive_failures:<3}",
            last_text,
        ]
        if row.state_reason:
            parts.append(f"({row.state_reason})")
        print(" ".join(parts))
    return 0


def _enqueue(settings: Settings, key: str) -> int:
    """Takes no lock, never migrates or recovers: a running server does the work."""
    db = _open_current(settings)
    try:
        with db.write() as s:
            source = s.scalars(select(Source).where(Source.key == key)).one_or_none()
            if source is None:
                print(f"no source {key}: see `tnl sources list`")
                return 1
            job_id = queue.enqueue(
                s,
                JOB_KIND,
                {"source_key": key},
                now=utcnow(),
                dedupe_key=dedupe_key(f"source:{key}"),
            )
            state = source.state
    finally:
        db.dispose()
    if job_id is None:
        print(f"{key}: a run is already queued or running")
    else:
        print(f"{key}: run enqueued as job {job_id}; a running server does it")
    if state not in RUNNABLE_STATES:
        print(f"note: {key} is {state}, so the run will only record that")
    return 0


def _run_inline(settings: Settings, key: str) -> int:
    from tnl.runtime import InstanceRunningError, build_runtime, instance_lock

    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("tnl").setLevel(logging.INFO)
    try:
        with instance_lock(settings.db_path):
            runtime = build_runtime(settings)  # migrates and syncs the registry (B7)
            try:
                runtime.recover()
                return asyncio.run(_inline(runtime, key))
            finally:
                runtime.db.dispose()
    except InstanceRunningError as exc:
        print(exc, file=sys.stderr)
        return EXIT_LOCKED


async def _inline(runtime: Runtime, key: str) -> int:
    db, settings = runtime.db, runtime.settings
    try:

        def known() -> bool:
            with db.read() as s:
                return s.scalar(select(Source.id).where(Source.key == key)) is not None

        if not await run_db(known):
            print(f"no source {key}: see `tnl sources list`")
            return 1
        return await settle_inline(
            lambda: run_source(db, runtime.fetcher, settings, key),
            key=key,
            describe=lambda exc: scrub(_describe(exc), settings),
        )
    finally:
        await runtime.aclose()


def _replay(settings: Settings, key: str) -> int:
    db = _open_current(settings)
    try:
        with db.write() as s:
            source = s.scalars(select(Source).where(Source.key == key)).one_or_none()
            if source is None:
                print(f"no source {key}: see `tnl sources list`")
                return 1
            connector = CONNECTORS.get(source.connector)
            if connector is None:
                print(f"{key}: connector {source.connector} is not built")
                return 1
            result = replay_rejected(
                s, source, connector.to_record, now=utcnow(), secrets=secrets_of(settings)
            )
    finally:
        db.dispose()
    print(
        f"{key}: {result.new} new, {result.seen_again} seen again, {result.versions} versions "
        "from rejected rows"
    )
    return 0


cli.register("sources", "sync, list, run or replay the sources", _handle, _configure)
