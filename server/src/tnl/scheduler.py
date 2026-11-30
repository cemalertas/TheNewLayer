"""Schedules that run on the wall clock and catch up once after the PC slept.

A schedule enqueues its job with the dedupe key ``schedule:<key>``. However long the gap,
a due schedule enqueues one job: catching up on the missed time is the source cursor's work,
not the schedule's. While the key is held by an active job the schedule stays due, so one
run follows as soon as the active one ends.
"""

from __future__ import annotations

import asyncio
import logging
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tnl import queue
from tnl.clock import utcnow
from tnl.db import Database, run_db
from tnl.db.models import Schedule

log = logging.getLogger(__name__)

# A new schedule starts within this many seconds (or within its interval, if shorter).
MAX_START_SPREAD_S = 600


@dataclass(frozen=True)
class ScheduleSpec:
    key: str
    job_kind: str
    payload: dict[str, Any]
    interval_s: int


def dedupe_key(key: str) -> str:
    return f"schedule:{key}"


def sync_schedules(s: Session, wanted: Sequence[ScheduleSpec], *, now: datetime) -> None:
    """Upsert ``wanted`` by key and disable every other schedule; never commits.

    ``next_run_at`` of an existing key is never changed. A new key starts after
    ``crc32(key) % min(interval_s, 600)`` seconds, so schedules do not all start at once.
    Call it only with ``all_schedules(...)``: whatever it is not given is disabled.
    """
    keys = [spec.key for spec in wanted]
    repeated = sorted({k for k in keys if keys.count(k) > 1})
    if repeated:
        raise ValueError(f"schedule keys given more than once: {', '.join(repeated)}")
    for spec in wanted:
        if spec.interval_s < 1:
            raise ValueError(f"schedule {spec.key}: interval_s must be at least 1")

    existing = {row.key: row for row in s.scalars(select(Schedule))}
    for spec in wanted:
        row = existing.get(spec.key)
        if row is None:
            spread = zlib.crc32(spec.key.encode()) % min(spec.interval_s, MAX_START_SPREAD_S)
            s.add(
                Schedule(
                    key=spec.key,
                    job_kind=spec.job_kind,
                    payload=spec.payload,
                    interval_s=spec.interval_s,
                    next_run_at=now + timedelta(seconds=spread),
                    last_run_at=None,
                    enabled=True,
                )
            )
        else:
            row.job_kind = spec.job_kind
            row.payload = spec.payload
            row.interval_s = spec.interval_s
            row.enabled = True
    for key, row in existing.items():
        if key not in keys:
            row.enabled = False
    s.flush()


def tick(s: Session, *, now: datetime) -> int:
    """Enqueue one job for each enabled schedule that is due; returns how many were enqueued.

    A schedule whose key is still held by an active job is left due; never commits.
    """
    due = s.scalars(
        select(Schedule)
        .where(Schedule.enabled.is_(True), Schedule.next_run_at <= now)
        .order_by(Schedule.next_run_at, Schedule.key)
    ).all()
    enqueued = 0
    for row in due:
        job_id = queue.enqueue(
            s, row.job_kind, row.payload, now=now, dedupe_key=dedupe_key(row.key)
        )
        if job_id is None:
            continue
        row.last_run_at = now
        row.next_run_at = now + timedelta(seconds=row.interval_s)
        enqueued += 1
    s.flush()
    return enqueued


class Scheduler:
    """Calls :func:`tick` every ``tick_s`` with the wall-clock time, until stopped."""

    def __init__(
        self, db: Database, *, clock: Callable[[], datetime] = utcnow, tick_s: float = 30.0
    ) -> None:
        self.db = db
        self.clock = clock
        self.tick_s = tick_s

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await run_db(self._tick)
            except Exception:
                log.exception("schedule tick failed; trying again in %s s", self.tick_s)
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.tick_s)
            except TimeoutError:
                pass

    def _tick(self) -> int:
        with self.db.write() as s:
            return tick(s, now=self.clock())
