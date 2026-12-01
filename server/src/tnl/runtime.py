"""Builds the running application once: database, handlers, worker and scheduler.

One instance per database. ``tnl serve``, ``tnl queue run`` and ``tnl sources run --inline``
take :func:`instance_lock` before they touch the database, hold it for their whole life,
and only then call :meth:`Runtime.recover`. Commands that only read or enqueue take no lock,
never migrate and never recover: they open the database with :func:`open_current`.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from alembic.migration import MigrationContext
from sqlalchemy.orm import Session

from tnl import events, intake, queue
from tnl.clock import utcnow
from tnl.config import Settings
from tnl.db import Database, run_db
from tnl.db.migrate import head_revision, upgrade
from tnl.embed import JOB_KIND as EMBED_JOB_KIND
from tnl.embed import Embedder, FastEmbedEmbedder, rebuild_vec_index
from tnl.embed import make_handlers as embed_handlers
from tnl.fetch.client import Fetcher
from tnl.llm.governor import Governor, caps_from_settings
from tnl.queue import Job
from tnl.registry import load_registry, sync_registry
from tnl.scheduler import Scheduler, ScheduleSpec, sync_schedules
from tnl.worker import Handler, JobControl, Worker, selftest_handlers

log = logging.getLogger(__name__)


class InstanceRunningError(RuntimeError):
    """Another process holds the instance lock of this database."""


class SchemaNotCurrentError(RuntimeError):
    """The database is missing or not at the newest revision."""


def lock_path(db_path: Path) -> Path:
    return Path(f"{db_path.resolve()}.lock")


@contextmanager
def instance_lock(db_path: Path) -> Iterator[None]:
    """Hold an exclusive OS lock on ``<resolved db path>.lock`` for the ``with`` block.

    The operating system drops the lock when the process ends, however it ends. The lock
    file itself is left in place; only the lock on it matters.
    """
    path = lock_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        try:
            _lock(handle)
        except OSError as exc:
            raise InstanceRunningError(
                f"another instance holds the lock {path}: one process per database"
            ) from exc
        try:
            yield
        finally:
            _unlock(handle)


if sys.platform == "win32":
    import msvcrt

    def _lock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(handle: IO[bytes]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def open_current(db_path: Path) -> Database:
    """Open an existing database without migrating it, for commands that read or enqueue.

    Raises ``SchemaNotCurrentError`` when there is no file or its schema is not the newest.
    """
    if not db_path.is_file():
        raise SchemaNotCurrentError(f"no database at {db_path}: run `tnl db upgrade`")
    db = Database(db_path)
    with db.read() as s:
        current = MigrationContext.configure(s.connection()).get_current_revision()
    head = head_revision()
    if current != head:
        db.dispose()
        raise SchemaNotCurrentError(
            f"the database {db_path} is at revision {current or 'none'}, the code expects "
            f"{head}: run `tnl db upgrade`"
        )
    return db


@dataclass
class Runtime:
    settings: Settings
    db: Database
    handlers: dict[str, Handler]
    worker: Worker
    scheduler: Scheduler
    fetcher: Fetcher
    embedder: Embedder
    governor: Governor

    def recover(self) -> None:
        """Clean up after a process that ended without shutting down. Call it only while
        holding :func:`instance_lock`: it ends every lease but this worker's own, and closes
        every source run still marked running as interrupted."""
        with self.db.write() as s:
            now = utcnow()
            ended = queue.release_stale(s, now=now, keep_owner=self.worker.owner)
            closed = intake.close_orphaned_runs(s, now=now)
        if ended:
            log.info("recover: %s leases of an ended process were given back", ended)
        if closed:
            log.info("recover: %s source runs of an ended process were closed", closed)

    def close_interrupted_runs(self) -> int:
        """Close the source runs still marked running, as :meth:`recover` does; for a worker
        about to be started again in this process (its stop cancelled the jobs that ran them).
        Only the worker runs sources while the server holds the instance lock."""
        with self.db.write() as s:
            closed = intake.close_orphaned_runs(s, now=utcnow())
        if closed:
            log.info("%s source runs interrupted by the worker's stop were closed", closed)
        return closed

    async def aclose(self) -> None:
        """Close what needs an event loop to close: the fetcher's connections. The caller
        still disposes the database."""
        await self.fetcher.aclose()


def build_runtime(settings: Settings) -> Runtime:
    """Open and migrate the database, register the handlers, sync the source registry and
    then the schedules (in one transaction).

    It does not recover: the caller takes the instance lock first, then calls ``recover``.
    """
    db = Database(settings.db_path)
    try:
        upgrade(db)
        rebuild_vec_index(db)
        embedder = FastEmbedEmbedder()  # loads its model on first use, not here
        entries = load_registry()
        fetcher = Fetcher(db=db, github_token=settings.github_token)
        handlers = selftest_handlers(db)
        handlers["events.prune"] = _prune_handler(db)
        handlers.update(intake.make_handlers(db, fetcher, settings))
        handlers.update(embed_handlers(db, embedder))
        runtime = Runtime(
            settings=settings,
            db=db,
            handlers=handlers,
            worker=Worker(db, handlers, concurrency=settings.worker_concurrency),
            scheduler=Scheduler(db),
            fetcher=fetcher,
            embedder=embedder,
            governor=Governor(db, caps_from_settings(settings)),
        )
        with db.write() as s:
            now = utcnow()
            sync_registry(s, entries, settings, now=now)
            sync_schedules(s, all_schedules(runtime, s), now=now)
    except BaseException:
        db.dispose()
        raise
    return runtime


def all_schedules(runtime: Runtime, s: Session) -> list[ScheduleSpec]:
    """Every schedule of the application: the one list ``sync_schedules`` ever receives."""
    return wanted_schedules(s)


def wanted_schedules(s: Session) -> list[ScheduleSpec]:
    """The schedules: events.prune, embed.missing and one per runnable source (read from the
    database).

    Commands that sync the registry without a runtime (``tnl sources sync``) use it too.
    """
    prune = ScheduleSpec(key="events.prune", job_kind="events.prune", payload={}, interval_s=3600)
    embed = ScheduleSpec(key=EMBED_JOB_KIND, job_kind=EMBED_JOB_KIND, payload={}, interval_s=600)
    return [prune, embed, *intake.source_schedules(s)]


def _prune_handler(db: Database) -> Handler:
    def prune() -> int:
        with db.write() as s:
            return events.prune(s, now=utcnow())

    async def handler(job: Job, control: JobControl) -> None:
        deleted = await run_db(prune)
        log.info("events.prune deleted %s events", deleted)

    return handler
