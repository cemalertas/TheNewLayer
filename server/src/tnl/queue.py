"""The leased work queue in the ``work_queue`` table.

Every function takes an open write ``Session`` and never commits: the caller's transaction
holds the change, together with any event it emits.

A job has three counters, and they are never mixed:

- ``attempts`` counts handler failures. Only ``fail`` raises it.
- ``interrupts`` counts leases that ended with their process: ``release_stale`` requeuing
  a job, ``claim`` taking a job whose lease lapsed, or ``give_back`` returning a job whose
  outcome could not be recorded. An interrupt never spends an attempt.
- ``deferrals`` counts ``defer`` calls.

Each one is bounded, and every transition to ``dead`` emits ``job.dead`` naming the reason.
A lease belongs to ``lease_owner`` while the job is ``leased``; the functions that act on a
lease change nothing when it is no longer the caller's.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import (
    ColumnElement,
    CursorResult,
    Result,
    and_,
    case,
    func,
    insert,
    literal,
    null,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.orm import Session

from tnl import events
from tnl.db.models import JOB_STATES, UtcDateTime, WorkJob

MAX_INTERRUPTS = 5
MAX_DEFERRALS = 500
# A longer error is cut when stored; its start (type and message) is kept.
MAX_ERROR_CHARS = 4000

# Objects of WorkJob already loaded in the caller's session are refreshed, not left stale.
_SYNC = {"synchronize_session": "fetch"}


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    lease_owner: str


def backoff_s(attempts: int) -> float:
    """Seconds to wait after the ``attempts``-th failure: 60, 120, 240, ... at most 3600."""
    return float(min(60 * 2 ** (attempts - 1), 3600))


def enqueue(
    s: Session,
    kind: str,
    payload: dict[str, Any],
    *,
    now: datetime,
    dedupe_key: str | None = None,
    priority: int = 0,
    run_after: datetime | None = None,
    max_attempts: int = 5,
) -> int | None:
    """Add a queued job and return its id; ``None`` when an active job holds ``dedupe_key``."""
    if dedupe_key is not None and active_job_id(s, dedupe_key) is not None:
        return None
    stmt = (
        insert(WorkJob)
        .values(
            kind=kind,
            payload=payload,
            dedupe_key=dedupe_key,
            state="queued",
            priority=priority,
            run_after=now if run_after is None else run_after,
            max_attempts=max_attempts,
            created_at=now,
        )
        .returning(WorkJob.id)
    )
    return s.execute(stmt).scalar_one()


def active_job_id(s: Session, dedupe_key: str) -> int | None:
    """The queued or leased job holding ``dedupe_key``, if any."""
    stmt = select(WorkJob.id).where(
        WorkJob.dedupe_key == dedupe_key, WorkJob.state.in_(("queued", "leased"))
    )
    return s.execute(stmt).scalar_one_or_none()


def claim(
    s: Session,
    *,
    owner: str,
    now: datetime,
    lease_s: float = 300.0,
    kinds: Sequence[str] | None = None,
    limit: int = 1,
    exclude: Collection[int] = (),
) -> list[Job]:
    """Lease up to ``limit`` jobs to ``owner``, highest priority first, then oldest id.

    Takes queued jobs whose ``run_after`` has come and leased jobs whose lease lapsed (an
    interrupt each), never an id in ``exclude``. One statement selects the jobs and updates
    them: a selected lapsed job whose interrupt is the ``MAX_INTERRUPTS``-th goes to
    ``dead`` instead of to the caller, so a claim can return fewer jobs than ``limit``.
    Jobs outside the selection are never touched.
    """
    if limit <= 0:
        return []
    due = and_(WorkJob.state == "queued", WorkJob.run_after <= now)
    lapsed = and_(WorkJob.state == "leased", WorkJob.lease_until < now)
    pick = (
        select(WorkJob.id)
        .where(or_(due, lapsed), _scope(kinds, exclude))
        .order_by(WorkJob.priority.desc(), WorkJob.id)
        .limit(limit)
    )
    # SET reads the row as it was: a selected job that was leased had its lease lapse.
    was_leased = WorkJob.state == "leased"
    dies = and_(was_leased, WorkJob.interrupts >= MAX_INTERRUPTS - 1)
    error = f"interrupted {MAX_INTERRUPTS} times"

    def unless_dies(leased: Any, dead: Any) -> Any:
        return case((dies, dead), else_=leased)

    stmt = (
        update(WorkJob)
        .where(WorkJob.id.in_(pick))
        .values(
            state=unless_dies("leased", "dead"),
            interrupts=WorkJob.interrupts + case((was_leased, 1), else_=0),
            lease_owner=unless_dies(owner, null()),
            lease_until=unless_dies(_utc(now + timedelta(seconds=lease_s)), null()),
            started_at=unless_dies(_utc(now), WorkJob.started_at),
            finished_at=unless_dies(WorkJob.finished_at, _utc(now)),
            last_error=unless_dies(WorkJob.last_error, error),
        )
        .returning(
            WorkJob.id,
            WorkJob.kind,
            WorkJob.payload,
            WorkJob.attempts,
            WorkJob.max_attempts,
            WorkJob.priority,
            WorkJob.state,
        )
    )
    rows = sorted(s.execute(stmt, execution_options=_SYNC).all(), key=lambda r: (-r.priority, r.id))
    for r in rows:
        if r.state == "dead":
            _emit_dead(s, r.id, r.kind, now=now, reason="interrupts", error=error)
    return [
        Job(
            id=r.id,
            kind=r.kind,
            payload=r.payload,
            attempts=r.attempts,
            max_attempts=r.max_attempts,
            lease_owner=owner,
        )
        for r in rows
        if r.state == "leased"
    ]


def heartbeat(
    s: Session, job_id: int, *, owner: str, now: datetime, lease_s: float = 300.0
) -> bool:
    """Extend the caller's lease to ``now + lease_s``; false when the lease is not theirs."""
    stmt = (
        update(WorkJob)
        .where(_held(job_id, owner))
        .values(lease_until=now + timedelta(seconds=lease_s))
    )
    return _rowcount(s.execute(stmt, execution_options=_SYNC)) == 1


def complete(s: Session, job_id: int, *, owner: str, now: datetime) -> bool:
    """Mark the caller's job done; false when the lease is not theirs."""
    stmt = (
        update(WorkJob)
        .where(_held(job_id, owner))
        .values(state="done", finished_at=now, lease_owner=None, lease_until=None)
    )
    return _rowcount(s.execute(stmt, execution_options=_SYNC)) == 1


def fail(s: Session, job_id: int, *, owner: str, now: datetime, error: str) -> str:
    """Count a handler failure: requeue with backoff, or ``dead`` at ``max_attempts``.

    Returns ``"queued"``, ``"dead"`` or ``"lost"`` (the lease is not the caller's).
    """
    row = s.execute(
        select(WorkJob.kind, WorkJob.attempts, WorkJob.max_attempts).where(_held(job_id, owner))
    ).first()
    if row is None:
        return "lost"
    attempts = row.attempts + 1
    error = _clip(error)
    if attempts >= row.max_attempts:
        _bury(s, job_id, row.kind, now=now, reason="attempts", error=error, attempts=attempts)
        return "dead"
    _requeue(
        s,
        job_id,
        attempts=attempts,
        run_after=now + timedelta(seconds=backoff_s(attempts)),
        last_error=error,
    )
    return "queued"


def defer(
    s: Session, job_id: int, *, owner: str, now: datetime, run_after: datetime, reason: str
) -> str:
    """Give the job back to run again at ``run_after`` without spending an attempt.

    The reason is kept in ``last_error``. The ``MAX_DEFERRALS``-th deferral sends the job to
    ``dead``. Returns ``"queued"``, ``"dead"`` or ``"lost"`` (the lease is not the caller's).
    """
    row = s.execute(select(WorkJob.kind, WorkJob.deferrals).where(_held(job_id, owner))).first()
    if row is None:
        return "lost"
    deferrals = row.deferrals + 1
    if deferrals >= MAX_DEFERRALS:
        error = f"deferred {MAX_DEFERRALS} times"
        _bury(s, job_id, row.kind, now=now, reason="deferrals", error=error, deferrals=deferrals)
        return "dead"
    _requeue(s, job_id, deferrals=deferrals, run_after=run_after, last_error=_clip(reason))
    return "queued"


def bury(s: Session, job_id: int, *, owner: str, now: datetime, reason: str, error: str) -> bool:
    """Send the caller's job to ``dead`` at once (it can never run, e.g. no handler for it).

    Emits ``job.dead`` with ``reason``; false when the lease is not the caller's.
    """
    row = s.execute(select(WorkJob.kind).where(_held(job_id, owner))).first()
    if row is None:
        return False
    _bury(s, job_id, row.kind, now=now, reason=reason, error=_clip(error))
    return True


def release(s: Session, job_id: int, *, owner: str, now: datetime) -> bool:
    """Give the caller's job back at shutdown, counting nothing; false when not theirs."""
    if s.execute(select(WorkJob.id).where(_held(job_id, owner))).first() is None:
        return False
    _requeue(s, job_id)
    return True


def give_back(s: Session, job_id: int, *, owner: str, now: datetime) -> bool:
    """Give back the caller's job whose outcome could not be recorded: an interrupt.

    The job waits ``backoff_s(interrupts)`` before it can be claimed again, and the
    ``MAX_INTERRUPTS``-th interrupt sends it to ``dead``, so a handler whose outcome can never
    be written does not rerun without end (final review, finding 15). False when not theirs.
    """
    row = s.execute(select(WorkJob.kind, WorkJob.interrupts).where(_held(job_id, owner))).first()
    if row is None:
        return False
    interrupts = row.interrupts + 1
    if interrupts >= MAX_INTERRUPTS:
        error = f"interrupted {MAX_INTERRUPTS} times"
        _bury(s, job_id, row.kind, now=now, reason="interrupts", error=error, interrupts=interrupts)
        return True
    _requeue(
        s, job_id, interrupts=interrupts, run_after=now + timedelta(seconds=backoff_s(interrupts))
    )
    return True


def release_stale(s: Session, *, now: datetime, keep_owner: str | None = None) -> int:
    """Requeue every leased job not owned by ``keep_owner``, whatever its lease time.

    Each is an interrupt; a job that reaches ``MAX_INTERRUPTS`` goes to ``dead``. Returns
    the number of leases ended (requeued and dead together).
    """
    stale: ColumnElement[bool] = WorkJob.state == "leased"
    if keep_owner is not None:
        stale = and_(stale, or_(WorkJob.lease_owner.is_(None), WorkJob.lease_owner != keep_owner))
    buried = _bury_interrupted(s, stale, now=now)
    stmt = (
        update(WorkJob)
        .where(stale)
        .values(
            state="queued",
            interrupts=WorkJob.interrupts + 1,
            lease_owner=None,
            lease_until=None,
        )
    )
    return buried + _rowcount(s.execute(stmt, execution_options=_SYNC))


def counts(s: Session) -> dict[str, dict[str, int]]:
    """Jobs per kind and state; every state of a kind is present, zero when empty."""
    rows = s.execute(
        select(WorkJob.kind, WorkJob.state, func.count()).group_by(WorkJob.kind, WorkJob.state)
    ).all()
    out: dict[str, dict[str, int]] = {}
    for kind, state, n in rows:
        out.setdefault(kind, dict.fromkeys(JOB_STATES, 0))[state] = n
    return out


def _held(job_id: int, owner: str) -> ColumnElement[bool]:
    """The job is leased and the lease is ``owner``'s (lapsed or not, until someone takes it)."""
    return and_(WorkJob.id == job_id, WorkJob.state == "leased", WorkJob.lease_owner == owner)


def _scope(kinds: Sequence[str] | None, exclude: Collection[int]) -> ColumnElement[bool]:
    scope: ColumnElement[bool] = true()
    if kinds is not None:
        scope = and_(scope, WorkJob.kind.in_(list(kinds)))
    if exclude:
        scope = and_(scope, WorkJob.id.not_in(list(exclude)))
    return scope


def _requeue(s: Session, job_id: int, **values: Any) -> None:
    stmt = (
        update(WorkJob)
        .where(WorkJob.id == job_id)
        .values(state="queued", lease_owner=None, lease_until=None, **values)
    )
    s.execute(stmt, execution_options=_SYNC)


def _bury(
    s: Session, job_id: int, kind: str, *, now: datetime, reason: str, error: str, **counters: int
) -> None:
    """Send one job to ``dead`` and emit ``job.dead`` in the same transaction."""
    stmt = (
        update(WorkJob)
        .where(WorkJob.id == job_id)
        .values(
            state="dead",
            lease_owner=None,
            lease_until=None,
            finished_at=now,
            last_error=error,
            **counters,
        )
    )
    s.execute(stmt, execution_options=_SYNC)
    _emit_dead(s, job_id, kind, now=now, reason=reason, error=error)


def _bury_interrupted(s: Session, leased: ColumnElement[bool], *, now: datetime) -> int:
    """Send the jobs matching ``leased`` whose next interrupt is the last one to ``dead``."""
    error = f"interrupted {MAX_INTERRUPTS} times"
    stmt = (
        update(WorkJob)
        .where(leased, WorkJob.interrupts >= MAX_INTERRUPTS - 1)
        .values(
            state="dead",
            interrupts=WorkJob.interrupts + 1,
            lease_owner=None,
            lease_until=None,
            finished_at=now,
            last_error=error,
        )
        .returning(WorkJob.id, WorkJob.kind)
    )
    rows = sorted(s.execute(stmt, execution_options=_SYNC).all())
    for job_id, kind in rows:
        _emit_dead(s, job_id, kind, now=now, reason="interrupts", error=error)
    return len(rows)


def _emit_dead(
    s: Session, job_id: int, kind: str, *, now: datetime, reason: str, error: str
) -> None:
    data = {"job_id": job_id, "kind": kind, "reason": reason, "error": error}
    events.emit(s, "job.dead", data, now=now)


def _clip(text: str) -> str:
    if len(text) <= MAX_ERROR_CHARS:
        return text
    return f"{text[:MAX_ERROR_CHARS]}\n[cut: {len(text)} characters in all]"


def _utc(value: datetime) -> ColumnElement[datetime]:
    """A bound datetime that goes through ``UtcDateTime`` inside a CASE expression."""
    return literal(value, UtcDateTime())


def _rowcount(result: Result[Any]) -> int:
    return cast(CursorResult[Any], result).rowcount
