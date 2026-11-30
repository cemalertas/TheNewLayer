from __future__ import annotations

import asyncio
import zlib
from datetime import timedelta

import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tnl import queue
from tnl.db import Database
from tnl.db.models import Schedule, WorkJob
from tnl.scheduler import Scheduler, ScheduleSpec, sync_schedules, tick

HOURLY = ScheduleSpec(key="hourly", job_kind="k.hourly", payload={"a": 1}, interval_s=3600)


def _sync(db: Database, *specs: ScheduleSpec, now: object = NOW) -> None:
    with db.write() as s:
        sync_schedules(s, list(specs), now=now)  # type: ignore[arg-type]


def _tick(db: Database, now: object) -> int:
    with db.write() as s:
        return tick(s, now=now)  # type: ignore[arg-type]


def _schedule(db: Database, key: str) -> Schedule:
    with db.read() as s:
        row = s.scalars(select(Schedule).where(Schedule.key == key)).one()
        s.expunge(row)
        return row


def _set_next_run(db: Database, key: str, when: object) -> None:
    with db.write() as s:
        row = s.scalars(select(Schedule).where(Schedule.key == key)).one()
        row.next_run_at = when  # type: ignore[assignment]


def _jobs(db: Database) -> list[WorkJob]:
    with db.read() as s:
        rows = list(s.scalars(select(WorkJob).order_by(WorkJob.id)))
        s.expunge_all()
        return rows


def test_new_key_starts_after_a_spread_offset(db: Database) -> None:
    _sync(db, HOURLY)
    offset = zlib.crc32(b"hourly") % 600
    row = _schedule(db, "hourly")
    assert row.next_run_at == NOW + timedelta(seconds=offset)
    assert row.enabled
    assert row.last_run_at is None


def test_tick_enqueues_a_due_schedule_once(db: Database) -> None:
    _sync(db, HOURLY)
    due = _schedule(db, "hourly").next_run_at
    assert _tick(db, due - timedelta(seconds=1)) == 0
    assert _tick(db, due) == 1
    assert _tick(db, due) == 0
    jobs = _jobs(db)
    assert [(j.kind, j.payload, j.dedupe_key) for j in jobs] == [
        ("k.hourly", {"a": 1}, "schedule:hourly")
    ]
    row = _schedule(db, "hourly")
    assert row.last_run_at == due
    assert row.next_run_at == due + timedelta(seconds=3600)


def test_tick_after_long_sleep_enqueues_once(db: Database) -> None:
    _sync(db, HOURLY)
    t = NOW + timedelta(minutes=5)
    _set_next_run(db, "hourly", t)
    wake = t + timedelta(hours=9)
    assert _tick(db, wake) == 1
    assert len(_jobs(db)) == 1
    assert _schedule(db, "hourly").next_run_at == wake + timedelta(seconds=3600)
    assert _tick(db, wake) == 0
    assert len(_jobs(db)) == 1


def test_tick_while_the_previous_job_is_active_leaves_the_schedule_due(db: Database) -> None:
    _sync(db, HOURLY)
    t = NOW + timedelta(minutes=5)
    _set_next_run(db, "hourly", t)
    assert _tick(db, t) == 1
    first = _jobs(db)[0].id
    with db.write() as s:  # the run began before the PC slept and is still leased
        assert [j.id for j in queue.claim(s, owner="w", now=t)] == [first]
    due = _schedule(db, "hourly").next_run_at
    late = due + timedelta(hours=9)
    assert _tick(db, late) == 0
    assert len(_jobs(db)) == 1
    row = _schedule(db, "hourly")
    assert row.next_run_at == due
    assert row.last_run_at == t
    with db.write() as s:
        assert queue.complete(s, first, owner="w", now=late)
    after = late + timedelta(seconds=30)
    assert _tick(db, after) == 1
    jobs = _jobs(db)
    assert len(jobs) == 2
    assert jobs[1].state == "queued"
    assert _schedule(db, "hourly").next_run_at == after + timedelta(seconds=3600)


def test_sync_keeps_next_run_at_of_existing_keys(db: Database) -> None:
    _sync(db, HOURLY)
    before = _schedule(db, "hourly").next_run_at
    changed = ScheduleSpec(key="hourly", job_kind="k.other", payload={"b": 2}, interval_s=60)
    _sync(db, changed, now=NOW + timedelta(days=3))
    row = _schedule(db, "hourly")
    assert row.next_run_at == before
    assert (row.job_kind, row.payload, row.interval_s, row.enabled) == (
        "k.other",
        {"b": 2},
        60,
        True,
    )


def test_sync_disables_removed_keys(db: Database) -> None:
    other = ScheduleSpec(key="other", job_kind="k.other", payload={}, interval_s=60)
    _sync(db, HOURLY, other)
    _sync(db, other)
    assert not _schedule(db, "hourly").enabled
    assert _schedule(db, "other").enabled
    _set_next_run(db, "hourly", NOW - timedelta(days=1))
    assert _tick(db, NOW + timedelta(days=1)) == 1  # only "other"; the disabled one never runs
    assert [j.dedupe_key for j in _jobs(db)] == ["schedule:other"]
    _sync(db, HOURLY, other)  # a key that comes back is enabled again
    assert _schedule(db, "hourly").enabled


def test_sync_refuses_a_repeated_key(db: Database) -> None:
    with pytest.raises(ValueError, match="hourly"):
        _sync(db, HOURLY, HOURLY)


async def test_scheduler_ticks_on_the_wall_clock_until_stopped(db: Database) -> None:
    _sync(db, HOURLY)
    clock_now = [NOW]
    scheduler = Scheduler(db, clock=lambda: clock_now[0], tick_s=0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(scheduler.run(stop))
    await asyncio.sleep(0.05)
    assert _jobs(db) == []  # not due yet
    clock_now[0] = NOW + timedelta(days=2)  # the PC slept for two days
    async with asyncio.timeout(5):
        while True:  # the database is polled: no event tells the test that a tick ran
            if _jobs(db):
                break
            await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert len(_jobs(db)) == 1
