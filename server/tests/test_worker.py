from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tnl import queue
from tnl.db import Database
from tnl.db.models import Event, WorkJob
from tnl.worker import Handler, JobControl, RetryLater, Worker


class FakeClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _enqueue(
    db: Database, kind: str, payload: dict[str, object] | None = None, **kw: object
) -> int:
    with db.write() as s:
        job_id = queue.enqueue(s, kind, payload or {}, now=NOW, **kw)  # type: ignore[arg-type]
    assert job_id is not None
    return job_id


def _row(db: Database, job_id: int) -> WorkJob:
    with db.read() as s:
        job = s.get(WorkJob, job_id)
        assert job is not None
        s.expunge(job)
        return job


def _states(db: Database) -> dict[int, str]:
    with db.read() as s:
        return {r.id: r.state for r in s.execute(select(WorkJob.id, WorkJob.state))}


def _ok() -> Handler:
    async def handler(job: queue.Job, control: JobControl) -> None:
        return None

    return handler


def _raising(exc: BaseException) -> Handler:
    async def handler(job: queue.Job, control: JobControl) -> None:
        raise exc

    return handler


def _worker(db: Database, handlers: dict[str, Handler], **kw: object) -> Worker:
    kw.setdefault("clock", FakeClock())
    kw.setdefault("poll_s", 0.01)
    return Worker(db, handlers, owner="w", **kw)  # type: ignore[arg-type]


async def _until(check: Callable[[], bool], timeout_s: float = 5.0) -> None:
    """Wait until ``check()`` holds; fail the test after ``timeout_s``."""
    async with asyncio.timeout(timeout_s):
        while True:
            if check():
                return
            await asyncio.sleep(0.01)


async def test_handler_success_completes_the_job(db: Database) -> None:
    job_id = _enqueue(db, "ok")
    seen: list[queue.Job] = []

    async def handler(job: queue.Job, control: JobControl) -> None:
        seen.append(job)

    assert await _worker(db, {"ok": handler}).run_until_idle() == 1
    assert [j.id for j in seen] == [job_id]
    row = _row(db, job_id)
    assert row.state == "done"
    assert row.finished_at == NOW
    assert row.lease_owner is None


async def test_exception_requeues_with_backoff(db: Database) -> None:
    job_id = _enqueue(db, "bad")
    await _worker(db, {"bad": _raising(ValueError("boom"))}).run_until_idle()
    row = _row(db, job_id)
    assert row.state == "queued"
    assert row.attempts == 1
    assert row.run_after == NOW + timedelta(seconds=60)
    assert row.last_error == "ValueError: boom"


async def test_retry_later_defers_without_spending_an_attempt(db: Database) -> None:
    job_id = _enqueue(db, "later")
    await _worker(db, {"later": _raising(RetryLater(30, "rate limit"))}).run_until_idle()
    row = _row(db, job_id)
    assert row.state == "queued"
    assert row.attempts == 0
    assert row.deferrals == 1
    assert row.run_after == NOW + timedelta(seconds=30)
    assert row.last_error == "rate limit"


async def test_unknown_kind_goes_dead_with_a_reason(db: Database) -> None:
    job_id = _enqueue(db, "nope")
    await _worker(db, {"ok": _ok()}).run_until_idle()
    row = _row(db, job_id)
    assert row.state == "dead"
    assert row.last_error == "no handler for kind nope"
    with db.read() as s:
        dead = [e.data for e in s.scalars(select(Event).where(Event.type == "job.dead"))]
    assert dead == [
        {
            "job_id": job_id,
            "kind": "nope",
            "reason": "no_handler",
            "error": "no handler for kind nope",
        }
    ]


async def test_poison_job_does_not_block_the_others(db: Database) -> None:
    clock = FakeClock()
    poison = _enqueue(db, "poison")
    good = [_enqueue(db, "good") for _ in range(5)]
    worker = _worker(db, {"poison": _raising(RuntimeError("always")), "good": _ok()}, clock=clock)
    await worker.run_until_idle()
    states = _states(db)
    assert [states[g] for g in good] == ["done"] * 5
    assert states[poison] == "queued"
    for _ in range(10):  # step past each backoff until the poison job has spent its attempts
        clock.now += timedelta(hours=1)
        await worker.run_until_idle()
    row = _row(db, poison)
    assert row.state == "dead"
    assert row.attempts == 5
    assert [_states(db)[g] for g in good] == ["done"] * 5


async def test_concurrency_and_kind_limits_are_respected(db: Database) -> None:
    for _ in range(4):
        _enqueue(db, "slow")
    for _ in range(6):
        _enqueue(db, "fast")
    running: dict[str, int] = {"slow": 0, "fast": 0}
    peak = {"slow": 0, "total": 0}

    def tracked(kind: str) -> Handler:
        async def handler(job: queue.Job, control: JobControl) -> None:
            running[kind] += 1
            peak["slow"] = max(peak["slow"], running["slow"])
            peak["total"] = max(peak["total"], running["slow"] + running["fast"])
            await asyncio.sleep(0.05)
            running[kind] -= 1

        return handler

    worker = _worker(
        db,
        {"slow": tracked("slow"), "fast": tracked("fast")},
        concurrency=3,
        kind_limits={"slow": 1},
    )
    assert await worker.run_until_idle() == 10
    assert peak["slow"] == 1
    assert peak["total"] == 3
    assert set(_states(db).values()) == {"done"}


async def test_long_job_keeps_its_lease_by_heartbeat(db: Database) -> None:
    clock = FakeClock()
    job_id = _enqueue(db, "long")
    started = asyncio.Event()
    finish = asyncio.Event()

    async def handler(job: queue.Job, control: JobControl) -> None:
        started.set()
        await finish.wait()

    worker = _worker(db, {"long": handler}, clock=clock, lease_s=0.3)
    task = asyncio.create_task(worker.run_until_idle())
    await started.wait()
    clock.now = NOW + timedelta(seconds=60)  # far past the 0.3 s lease

    def renewed() -> bool:
        lease_until = _row(db, job_id).lease_until
        return lease_until is not None and lease_until > clock.now

    await _until(renewed)  # the worker's heartbeat, every lease_s / 3, moved the lease on
    with db.write() as s:
        assert queue.claim(s, owner="other", now=clock.now) == []
    finish.set()
    assert await task == 1
    row = _row(db, job_id)
    assert row.state == "done"
    assert row.interrupts == 0


async def test_worker_does_not_reclaim_a_job_it_is_still_running(db: Database) -> None:
    clock = FakeClock()
    job_id = _enqueue(db, "long")
    calls = 0
    started = asyncio.Event()
    finish = asyncio.Event()

    async def handler(job: queue.Job, control: JobControl) -> None:
        nonlocal calls
        calls += 1
        started.set()
        await finish.wait()

    # lease_s 300: the first heartbeat would come after 100 s, so none happens in this test.
    worker = _worker(db, {"long": handler}, clock=clock, lease_s=300.0, concurrency=2)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    await started.wait()
    clock.now = NOW + timedelta(seconds=1000)  # the lease has lapsed; nobody renewed it
    await asyncio.sleep(0.2)  # many polls of 10 ms, each one a claim
    finish.set()
    await _until(lambda: _row(db, job_id).state == "done")
    stop.set()
    await task
    assert calls == 1
    row = _row(db, job_id)
    assert row.interrupts == 0


async def test_stop_gives_running_jobs_back(db: Database) -> None:
    job_id = _enqueue(db, "long")
    started = asyncio.Event()

    async def handler(job: queue.Job, control: JobControl) -> None:
        started.set()
        await asyncio.sleep(60)

    worker = _worker(db, {"long": handler})
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop, grace_s=0.1))
    await started.wait()
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    row = _row(db, job_id)
    assert row.state == "queued"
    assert row.lease_owner is None
    assert (row.attempts, row.interrupts, row.deferrals) == (0, 0, 0)
    assert row.run_after == NOW


async def test_stop_waits_for_handlers_that_end_within_the_grace(db: Database) -> None:
    job_id = _enqueue(db, "short")
    started = asyncio.Event()

    async def handler(job: queue.Job, control: JobControl) -> None:
        started.set()
        await asyncio.sleep(0.1)

    worker = _worker(db, {"short": handler})
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop, grace_s=5.0))
    await started.wait()
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert _row(db, job_id).state == "done"


async def test_handler_heartbeat_extends_the_lease(db: Database) -> None:
    clock = FakeClock()
    job_id = _enqueue(db, "beat")

    leases: list[datetime | None] = []

    async def handler(job: queue.Job, control: JobControl) -> None:
        clock.now = NOW + timedelta(seconds=500)
        await control.heartbeat()
        leases.append(_row(db, job_id).lease_until)

    await _worker(db, {"beat": handler}, clock=clock).run_until_idle()
    assert leases == [NOW + timedelta(seconds=800)]
    assert _row(db, job_id).state == "done"


async def test_lost_lease_is_logged_and_the_worker_goes_on(db: Database) -> None:
    clock = FakeClock()
    lost = _enqueue(db, "lost")
    other = _enqueue(db, "ok")

    async def handler(job: queue.Job, control: JobControl) -> None:
        # Another worker takes the lapsed lease while this handler runs.
        later = NOW + timedelta(seconds=1000)
        with db.write() as s:
            assert [j.id for j in queue.claim(s, owner="thief", now=later)] == [lost]

    finished = await _worker(db, {"lost": handler, "ok": _ok()}, clock=clock).run_until_idle()
    assert finished == 1  # only the job whose outcome this worker recorded
    row = _row(db, lost)
    assert row.state == "leased"
    assert row.lease_owner == "thief"
    assert _row(db, other).state == "done"


async def test_run_goes_on_after_a_failed_claim(db: Database, monkeypatch: Any) -> None:
    job_id = _enqueue(db, "ok")
    real_claim = queue.claim
    failures = [RuntimeError("database is locked")]

    def flaky_claim(*args: Any, **kwargs: Any) -> list[queue.Job]:
        if failures:
            raise failures.pop()
        return real_claim(*args, **kwargs)

    monkeypatch.setattr(queue, "claim", flaky_claim)
    stop = asyncio.Event()
    task = asyncio.create_task(_worker(db, {"ok": _ok()}).run(stop))
    await _until(lambda: _row(db, job_id).state == "done")
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert failures == []


def _counters(row: WorkJob) -> tuple[int, int, int]:
    return (row.attempts, row.interrupts, row.deferrals)


async def test_failed_outcome_write_then_stop_leaves_no_lease(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = _enqueue(db, "ok")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    writes: list[int] = []

    def failing_complete(*args: Any, **kwargs: Any) -> bool:
        writes.append(1)
        loop.call_soon_threadsafe(stop.set)  # the server shuts down right after the failure
        raise RuntimeError("database is locked")

    monkeypatch.setattr(queue, "complete", failing_complete)
    worker = _worker(db, {"ok": _ok()}, poll_s=10.0)
    await asyncio.wait_for(worker.run(stop), timeout=5)
    assert writes == [1]
    row = _row(db, job_id)
    assert row.state == "queued"
    assert row.lease_owner is None
    assert _counters(row) == (0, 0, 0)


async def test_failed_outcome_write_is_given_back_and_run_again(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = _enqueue(db, "ok")
    real_complete = queue.complete
    failures = [RuntimeError("database is locked")]
    runs: list[int] = []

    def flaky_complete(*args: Any, **kwargs: Any) -> bool:
        if failures:
            raise failures.pop()
        return real_complete(*args, **kwargs)

    async def handler(job: queue.Job, control: JobControl) -> None:
        runs.append(job.id)

    monkeypatch.setattr(queue, "complete", flaky_complete)
    clock = FakeClock()
    # Final review finding 15: the give-back is an interrupt with backoff, so the job runs
    # again once its backoff (60 s) is over, not at once.
    assert await _worker(db, {"ok": handler}, clock=clock).run_until_idle() == 0
    assert runs == [job_id]
    clock.now += timedelta(seconds=60)
    assert await _worker(db, {"ok": handler}, clock=clock).run_until_idle() == 1
    assert runs == [job_id, job_id]  # given back with one interrupt, then run again
    row = _row(db, job_id)
    assert row.state == "done"
    assert _counters(row) == (0, 1, 0)


async def test_an_outcome_that_cannot_be_recorded_charges_an_interrupt_and_backs_off(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Final review finding 15: a persistent outcome-write failure gave the job back with
    # nothing counted and reclaimed it at once: the handler reran without end.
    job_id = _enqueue(db, "ok")
    runs: list[int] = []

    def broken_complete(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("database is locked")

    async def handler(job: queue.Job, control: JobControl) -> None:
        runs.append(job.id)

    monkeypatch.setattr(queue, "complete", broken_complete)
    clock = FakeClock()
    worker = _worker(db, {"ok": handler}, clock=clock)
    await asyncio.wait_for(worker.run_until_idle(), timeout=5)
    assert runs == [job_id]  # given back, not run again at once
    row = _row(db, job_id)
    assert (row.state, row.lease_owner) == ("queued", None)
    assert _counters(row) == (0, 1, 0)
    assert row.run_after.replace(tzinfo=NOW.tzinfo) == NOW + timedelta(seconds=60)
    # Each give-back is an interrupt: the job is dead after MAX_INTERRUPTS of them.
    for _ in range(queue.MAX_INTERRUPTS - 1):
        clock.now += timedelta(hours=2)
        await asyncio.wait_for(_worker(db, {"ok": handler}, clock=clock).run_until_idle(), 5)
    assert len(runs) == queue.MAX_INTERRUPTS
    assert _row(db, job_id).state == "dead"


async def test_stop_during_a_claim_starts_no_handler(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = _enqueue(db, "ok")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    real_claim = queue.claim
    started: list[int] = []

    def claim_then_stop(*args: Any, **kwargs: Any) -> list[queue.Job]:
        got = real_claim(*args, **kwargs)
        loop.call_soon_threadsafe(stop.set)  # stop arrives while the claim is in flight
        return got

    async def handler(job: queue.Job, control: JobControl) -> None:
        started.append(job.id)

    monkeypatch.setattr(queue, "claim", claim_then_stop)
    await asyncio.wait_for(_worker(db, {"ok": handler}).run(stop, grace_s=5.0), timeout=5)
    assert started == []
    row = _row(db, job_id)
    assert row.state == "queued"
    assert row.lease_owner is None
    assert _counters(row) == (0, 0, 0)


@pytest.mark.parametrize(
    "bad",
    [
        {"kind_limits": {"k": 0}},
        {"kind_limits": {"k": -1}},
        {"poll_s": 0.0},
        {"poll_s": -1.0},
        {"lease_s": 0.0},
        {"lease_s": -5.0},
        {"concurrency": 0},
    ],
)
def test_nonpositive_limits_and_intervals_are_refused(db: Database, bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        Worker(db, {}, **bad)
