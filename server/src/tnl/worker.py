"""The asyncio worker that runs queued jobs, and the ``tnl queue`` commands.

The worker leases jobs from :mod:`tnl.queue`, runs each in its own task and records the
outcome. A handler that returns completes its job; ``RetryLater`` defers it; any other
exception fails it (backoff, then ``dead``). Every running job is heartbeaten every
``lease_s / 3`` and its id is passed as ``exclude`` to ``claim``, so the worker never takes
back a job it is still running, even when the wall clock jumped past the lease (sleep).

The worker never calls ``release_stale``: only ``Runtime.recover()`` does, under the
instance lock. An outcome that finds the lease taken over is logged and dropped.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import secrets
import socket
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from tnl import cli, events, queue
from tnl.clock import utcnow
from tnl.config import Settings, load_settings
from tnl.db import Database, run_db
from tnl.db.models import Event, WorkJob
from tnl.queue import Job
from tnl.sqlite_guard import UnsafeSQLiteError

log = logging.getLogger(__name__)

# Exit code of a command that found another instance holding the database.
EXIT_LOCKED = 3


class RetryLater(Exception):
    """Raised by a handler: run the job again after ``delay_s``, without spending an attempt."""

    def __init__(self, delay_s: float, reason: str) -> None:
        super().__init__(reason)
        self.delay_s = delay_s
        self.reason = reason


class JobControl:
    """What a running handler may ask of the worker about its own job."""

    def __init__(self, worker: Worker, job: Job) -> None:
        self._worker = worker
        self._job = job

    async def heartbeat(self) -> None:
        """Extend the job's lease now (the worker also does so every ``lease_s / 3``)."""
        await self._worker._heartbeat(self._job)


Handler = Callable[[Job, JobControl], Awaitable[None]]


def _default_owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{secrets.token_hex(4)}"


class Worker:
    def __init__(
        self,
        db: Database,
        handlers: Mapping[str, Handler],
        *,
        owner: str | None = None,
        clock: Callable[[], datetime] = utcnow,
        concurrency: int = 4,
        poll_s: float = 1.0,
        lease_s: float = 300.0,
        kind_limits: Mapping[str, int] | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError(f"concurrency must be at least 1, not {concurrency}")
        self.db = db
        self.handlers = handlers  # not copied: handlers added to the mapping later are seen
        self.owner = owner or _default_owner()
        self.clock = clock
        self.concurrency = concurrency
        self.poll_s = poll_s
        self.lease_s = lease_s
        self.kind_limits = dict(kind_limits or {})
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._kinds: dict[int, str] = {}
        self._finished = 0

    async def run(self, stop: asyncio.Event, *, grace_s: float = 10.0) -> None:
        """Run jobs until ``stop`` is set, then shut down (see :meth:`_shutdown`).

        A claim that fails (the database busy past its timeout, say) is logged and tried
        again at the next poll: the loop of a long-running server does not end on it.
        """
        try:
            while not stop.is_set():
                try:
                    await self._fill()
                except Exception:
                    log.exception("claiming jobs failed; trying again in %s s", self.poll_s)
                await self._wait(stop)
        finally:
            await self._shutdown(grace_s)

    async def run_until_idle(self) -> int:
        """Run jobs until none is running and none can be claimed now.

        Returns the number of jobs whose outcome this worker recorded (done, requeued after
        a failure, deferred or dead); a job whose lease was taken over is not counted.
        """
        before = self._finished
        try:
            while True:
                started = await self._fill()
                if not self._tasks:
                    # A claim can bury a poison job and return nothing while others wait.
                    if started == 0 and not await run_db(self._has_claimable):
                        break
                    continue
                await self._wait(None)
        finally:
            await self._shutdown(0.0)
        return self._finished - before

    async def _fill(self) -> int:
        """Claim jobs for the free slots and start them; returns how many were started."""
        free = self.concurrency - len(self._tasks)
        if free <= 0:
            return 0
        running = dict(self._kinds)
        jobs = await run_db(lambda: self._claim(free, running))
        for job in jobs:
            self._start(job)
        return len(jobs)

    def _claim(self, free: int, running: dict[int, str]) -> list[Job]:
        now = self.clock()
        with self.db.write() as s:
            if not self.kind_limits:
                return queue.claim(
                    s, owner=self.owner, now=now, lease_s=self.lease_s, limit=free, exclude=running
                )
            # One job at a time, so that one claim never takes more of a kind than its limit.
            busy = Counter(running.values())
            claimed: list[Job] = []
            present: list[str] | None = None
            while len(claimed) < free:
                full = {k for k, n in self.kind_limits.items() if busy[k] >= n}
                kinds: list[str] | None = None
                if full:
                    if present is None:
                        present = _active_kinds(s)
                    kinds = [k for k in present if k not in full]
                    if not kinds:
                        break
                got = queue.claim(
                    s,
                    owner=self.owner,
                    now=now,
                    lease_s=self.lease_s,
                    kinds=kinds,
                    limit=1,
                    exclude=set(running) | {j.id for j in claimed},
                )
                if not got:
                    break
                claimed.extend(got)
                busy[got[0].kind] += 1
            return claimed

    def _has_claimable(self) -> bool:
        """Whether ``claim`` would find a job now; asked only while no job is running."""
        now = self.clock()
        due = and_(WorkJob.state == "queued", WorkJob.run_after <= now)
        lapsed = and_(WorkJob.state == "leased", WorkJob.lease_until < now)
        stmt = select(func.count()).select_from(WorkJob).where(or_(due, lapsed))
        with self.db.read() as s:
            return bool(s.scalar(stmt))

    def _start(self, job: Job) -> None:
        task = asyncio.create_task(self._execute(job), name=f"job-{job.id}")
        self._tasks[job.id] = task
        self._kinds[job.id] = job.kind
        task.add_done_callback(lambda t: self._forget(job.id, t))

    def _forget(self, job_id: int, task: asyncio.Task[None]) -> None:
        self._tasks.pop(job_id, None)
        self._kinds.pop(job_id, None)
        if not task.cancelled() and task.exception() is not None:
            log.error(
                "job %s: the worker could not record its outcome", job_id, exc_info=task.exception()
            )

    async def _wait(self, stop: asyncio.Event | None) -> None:
        """Wait until a job ends, ``stop`` is set or ``poll_s`` has passed."""
        waiters: set[asyncio.Future[Any]] = set(self._tasks.values())
        stopper = asyncio.ensure_future(stop.wait()) if stop is not None else None
        if stopper is not None:
            waiters.add(stopper)
        try:
            if waiters:
                await asyncio.wait(
                    waiters, timeout=self.poll_s, return_when=asyncio.FIRST_COMPLETED
                )
            else:
                await asyncio.sleep(self.poll_s)
        finally:
            if stopper is not None:
                stopper.cancel()

    async def _execute(self, job: Job) -> None:
        handler = self.handlers.get(job.kind)
        if handler is None:
            reason = f"no handler for kind {job.kind}"
            self._recorded(job, "dead", await run_db(lambda: self._bury(job, reason)))
            return
        beat = asyncio.create_task(self._beat(job), name=f"heartbeat-{job.id}")
        error: Exception | None = None
        try:
            # CancelledError is not caught: a cancelled job is given back by _shutdown.
            await handler(job, JobControl(self, job))
        except Exception as exc:
            error = exc
        finally:
            beat.cancel()
        if isinstance(error, RetryLater):
            retry = error
            outcome = await run_db(lambda: self._defer(job, retry))
            self._recorded(job, "deferred", outcome != "lost")
        elif error is not None:
            message = f"{type(error).__name__}: {error}"
            log.warning("job %s (%s) failed: %s", job.id, job.kind, message)
            outcome = await run_db(lambda: self._fail(job, message))
            self._recorded(job, f"failed ({outcome})", outcome != "lost")
        else:
            self._recorded(job, "done", await run_db(lambda: self._complete(job)))

    def _recorded(self, job: Job, outcome: str, held: bool) -> None:
        if held:
            self._finished += 1
        else:
            log.warning(
                "job %s (%s): lease lost before it could be marked %s", job.id, job.kind, outcome
            )

    def _complete(self, job: Job) -> bool:
        with self.db.write() as s:
            return queue.complete(s, job.id, owner=self.owner, now=self.clock())

    def _fail(self, job: Job, error: str) -> str:
        with self.db.write() as s:
            return queue.fail(s, job.id, owner=self.owner, now=self.clock(), error=error)

    def _defer(self, job: Job, exc: RetryLater) -> str:
        now = self.clock()
        run_after = now + timedelta(seconds=max(exc.delay_s, 0.0))
        with self.db.write() as s:
            return queue.defer(
                s, job.id, owner=self.owner, now=now, run_after=run_after, reason=exc.reason
            )

    def _bury(self, job: Job, error: str) -> bool:
        with self.db.write() as s:
            return queue.bury(
                s, job.id, owner=self.owner, now=self.clock(), reason="no_handler", error=error
            )

    async def _beat(self, job: Job) -> None:
        while True:
            await asyncio.sleep(self.lease_s / 3)
            try:
                await self._heartbeat(job)
            except Exception:
                log.exception("job %s (%s): heartbeat failed", job.id, job.kind)

    async def _heartbeat(self, job: Job) -> None:
        def beat() -> bool:
            with self.db.write() as s:
                return queue.heartbeat(
                    s, job.id, owner=self.owner, now=self.clock(), lease_s=self.lease_s
                )

        if not await run_db(beat):
            log.warning("job %s (%s): heartbeat found the lease taken over", job.id, job.kind)

    async def _shutdown(self, grace_s: float) -> None:
        """Wait up to ``grace_s`` for running jobs, cancel the rest and give their jobs back.

        After it no job is leased to this worker.
        """
        tasks = dict(self._tasks)
        if not tasks:
            return
        _, pending = await asyncio.wait(tasks.values(), timeout=grace_s)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        given_back = [job_id for job_id, task in tasks.items() if task in pending]
        if given_back:
            await run_db(lambda: self._release(given_back))

    def _release(self, job_ids: list[int]) -> None:
        now = self.clock()
        with self.db.write() as s:
            for job_id in job_ids:
                if queue.release(s, job_id, owner=self.owner, now=now):
                    log.info("job %s given back at shutdown", job_id)


def _active_kinds(s: Session) -> list[str]:
    stmt = select(WorkJob.kind).distinct().where(WorkJob.state.in_(("queued", "leased")))
    return sorted(s.scalars(stmt))


def selftest_handlers(db: Database) -> dict[str, Handler]:
    """The ``selftest.mark`` handler used by the restart test and ``tnl queue selftest``.

    Payload ``{"token": str, "sleep_s": float}``: emits ``selftest.start`` in one
    transaction, sleeps outside any transaction, then emits ``selftest.done`` with the token
    in a second transaction unless one exists already.
    """

    def start(job: Job, token: str) -> None:
        with db.write() as s:
            events.emit(s, "selftest.start", {"token": token, "job_id": job.id}, now=utcnow())

    def done(job: Job, token: str) -> None:
        with db.write() as s:
            exists = s.scalar(
                select(Event.id)
                .where(Event.type == "selftest.done", Event.data["token"].as_string() == token)
                .limit(1)
            )
            if exists is None:
                events.emit(s, "selftest.done", {"token": token, "job_id": job.id}, now=utcnow())

    async def mark(job: Job, control: JobControl) -> None:
        token = str(job.payload["token"])
        sleep_s = float(job.payload["sleep_s"])
        await run_db(lambda: start(job, token))
        await asyncio.sleep(sleep_s)
        await run_db(lambda: done(job, token))

    return {"selftest.mark": mark}


# --- tnl queue -------------------------------------------------------------------------------


def _configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="queue_command", required=True)
    run = actions.add_parser(
        "run", help="run queued jobs until none is left (takes the instance lock)"
    )
    selftest = actions.add_parser("selftest", help="enqueue selftest.mark jobs")
    selftest.add_argument("--jobs", type=int, required=True, help="number of jobs")
    selftest.add_argument("--sleep", type=float, required=True, help="seconds each job sleeps")
    counts = actions.add_parser("counts", help="jobs per kind and state")
    for sub in (run, selftest, counts):
        sub.add_argument("--db", type=Path, default=None, help="database file (default: settings)")


def _handle(namespace: argparse.Namespace) -> int:
    settings = load_settings()
    if namespace.db is not None:
        settings = replace(settings, db_path=namespace.db)
    try:
        if namespace.queue_command == "run":
            return _run(settings)
        if namespace.queue_command == "selftest":
            return _selftest(settings.db_path, jobs=namespace.jobs, sleep_s=namespace.sleep)
        return _counts(settings.db_path)
    except UnsafeSQLiteError as exc:
        print(exc, file=sys.stderr)
        return 1


def _run(settings: Settings) -> int:
    # Imported here: tnl.runtime imports this module.
    from tnl.runtime import InstanceRunningError, build_runtime, instance_lock

    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("tnl").setLevel(logging.INFO)
    try:
        with instance_lock(settings.db_path):
            runtime = build_runtime(settings)
            try:
                runtime.recover()
                finished = asyncio.run(runtime.worker.run_until_idle())
            finally:
                runtime.db.dispose()
    except InstanceRunningError as exc:
        print(exc, file=sys.stderr)
        return EXIT_LOCKED
    print(f"{finished} jobs finished")
    return 0


def _selftest(path: Path, *, jobs: int, sleep_s: float) -> int:
    from tnl.runtime import SchemaNotCurrentError, open_current

    try:
        db = open_current(path)
    except SchemaNotCurrentError as exc:
        print(exc)
        return 1
    try:
        now = utcnow()
        with db.write() as s:
            for _ in range(jobs):
                payload = {"token": secrets.token_hex(8), "sleep_s": sleep_s}
                queue.enqueue(s, "selftest.mark", payload, now=now)
    finally:
        db.dispose()
    print(f"{jobs} selftest.mark jobs enqueued")
    return 0


def _counts(path: Path) -> int:
    from tnl.runtime import SchemaNotCurrentError, open_current

    try:
        db = open_current(path)
    except SchemaNotCurrentError as exc:
        print(exc)
        return 1
    try:
        with db.read() as s:
            table = queue.counts(s)
    finally:
        db.dispose()
    for kind, states in sorted(table.items()):
        print(kind, " ".join(f"{state}={n}" for state, n in states.items()))
    if not table:
        print("no jobs")
    return 0


cli.register("queue", "run, fill or count the work queue", _handle, _configure)
