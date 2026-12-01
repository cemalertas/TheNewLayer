"""Sources: their state and counts, a manual run, pause and resume, and the AI governor."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tnl import queue
from tnl.api.deps import NowDep, RuntimeDep
from tnl.api.schemas import (
    BackendOut,
    BacklogOut,
    DeadJobOut,
    ErrorOut,
    GapOut,
    GovernorOut,
    RunOut,
    RunStartedOut,
    SourceOut,
    SourcesOut,
    StateIn,
)
from tnl.db.models import (
    Item,
    ItemSource,
    RejectedRecord,
    Schedule,
    ScreenResult,
    Source,
    SourceRun,
    WorkJob,
)
from tnl.embed import EMBED_ROLES, missing_count
from tnl.intake import JOB_KIND
from tnl.llm.governor import Governor
from tnl.registry import RUNNABLE_STATES, effective_state, is_runnable
from tnl.runtime import all_schedules
from tnl.scheduler import dedupe_key, sync_schedules
from tnl.trace import coverage_gaps

router = APIRouter(prefix="/api", tags=["sources"])

# States the owner cannot change: the registry or the settings decide them, or the source is gone.
FIXED_STATES = ("planned", "blocked", "needs_key", "needs_contact", "retired")
MAX_DEAD_JOBS = 50


def _reason(source: Source) -> str:
    why = f": {source.state_reason}" if source.state_reason else ""
    return f"{source.key} is {source.state}{why}"


def _source_outs(s: Session, now: datetime) -> list[SourceOut]:
    since = now - timedelta(hours=24)
    total = dict(
        s.execute(select(ItemSource.source_id, func.count()).group_by(ItemSource.source_id)).all()
    )
    recent = dict(
        s.execute(
            select(ItemSource.source_id, func.count())
            .where(ItemSource.first_seen_at >= since)
            .group_by(ItemSource.source_id)
        ).all()
    )
    rejected = dict(
        s.execute(
            select(RejectedRecord.source_id, func.count())
            .where(RejectedRecord.resolved_at.is_(None))
            .group_by(RejectedRecord.source_id)
        ).all()
    )
    newest_run = select(func.max(SourceRun.id)).group_by(SourceRun.source_id).scalar_subquery()
    last = {
        run.source_id: run
        for run in s.scalars(select(SourceRun).where(SourceRun.id.in_(newest_run)))
    }
    next_run = {
        row.key: row.next_run_at
        for row in s.scalars(select(Schedule).where(Schedule.enabled.is_(True)))
    }
    out: list[SourceOut] = []
    for source in s.scalars(select(Source).order_by(Source.role, Source.key)):
        run = last.get(source.id)
        gaps = coverage_gaps(s, source.id, now=now) if source.state in RUNNABLE_STATES else []
        out.append(
            SourceOut(
                key=source.key,
                name=source.name,
                role=source.role,
                connector=source.connector,
                state=source.state,
                state_reason=source.state_reason,
                owner_state=source.owner_state,
                note=source.note,
                interval_s=source.interval_s,
                next_run_at=next_run.get(f"source:{source.key}"),
                last_success_at=source.last_success_at,
                last_error=source.last_error,
                last_error_at=source.last_error_at,
                failure_streak=source.consecutive_failures,
                items_total=int(total.get(source.id, 0)),
                items_24h=int(recent.get(source.id, 0)),
                rejected_unresolved=int(rejected.get(source.id, 0)),
                last_run=None
                if run is None
                else RunOut(
                    id=run.id,
                    started_at=run.started_at,
                    finished_at=run.finished_at,
                    outcome=run.outcome,
                    complete=run.complete,
                    pages=run.pages,
                    items_new=run.items_new,
                    items_seen_again=run.items_seen_again,
                    versions=run.versions,
                    rejected=run.rejected,
                    error=run.error,
                ),
                coverage_gaps=[GapOut(start=a, end=b) for a, b in gaps],
            )
        )
    return out


def _backlog(s: Session, model: str) -> BacklogOut:
    dead = s.scalars(
        select(WorkJob)
        .where(WorkJob.state == "dead")
        .order_by(WorkJob.id.desc())
        .limit(MAX_DEAD_JOBS)
    )
    unscreened = s.scalar(
        select(func.count())
        .select_from(Item)
        .join(Source, Source.id == Item.source_id)
        .where(Source.role.in_(EMBED_ROLES), Item.id.not_in(select(ScreenResult.item_id)))
    )
    return BacklogOut(
        queue=queue.counts(s),
        dead_jobs=[
            DeadJobOut(
                id=job.id,
                kind=job.kind,
                attempts=job.attempts,
                last_error=job.last_error,
                finished_at=job.finished_at,
            )
            for job in dead
        ],
        unembedded=missing_count(s, model),
        unscreened=int(unscreened or 0),
    )


def governor_out(governor: Governor) -> GovernorOut:
    return GovernorOut(
        backends=[
            BackendOut(
                backend=st.backend,
                enabled=st.cap.enabled,
                scheduled_allowed=st.cap.scheduled_allowed,
                calls_today=st.calls_today,
                items_today=st.items_today,
                daily_calls=st.cap.daily_calls,
                daily_items=st.cap.daily_items,
                hours=st.cap.hours,
                paused_until=st.paused_until,
                manual_resume=st.manual_resume,
                reason=st.reason,
            )
            for st in governor.status()
        ]
    )


@router.get("/sources", operation_id="listSources", response_model=SourcesOut)
def list_sources(runtime: RuntimeDep, now: NowDep) -> SourcesOut:
    with runtime.db.read() as s:
        sources = _source_outs(s, now)
        backlog = _backlog(s, runtime.embedder.model)
    return SourcesOut(sources=sources, backlog=backlog, governor=governor_out(runtime.governor))


@router.post(
    "/sources/{key}/run",
    operation_id="runSource",
    status_code=202,
    response_model=RunStartedOut,
    responses={404: {"model": ErrorOut}, 409: {"model": ErrorOut}},
)
def run_source(key: str, runtime: RuntimeDep, now: NowDep) -> RunStartedOut:
    """Queue a run under the key the schedule uses, so a manual and a scheduled run of one
    source never overlap: when that key is active, the active job id comes back."""
    with runtime.db.write() as s:
        source = s.scalars(select(Source).where(Source.key == key)).one_or_none()
        if source is None:
            raise HTTPException(status_code=404, detail=f"no source {key}")
        if not is_runnable(source):
            raise HTTPException(status_code=409, detail=_reason(source))
        hold = dedupe_key(f"source:{key}")
        job_id = queue.enqueue(s, JOB_KIND, {"source_key": key}, now=now, dedupe_key=hold)
        if job_id is not None:
            return RunStartedOut(job_id=job_id, already_active=False)
        active = queue.active_job_id(s, hold)
        if active is None:  # cannot happen inside this transaction; never answer with a guess
            raise HTTPException(status_code=409, detail="the run could not be queued")
        return RunStartedOut(job_id=active, already_active=True)


@router.post(
    "/sources/{key}/state",
    operation_id="setSourceState",
    response_model=SourceOut,
    responses={404: {"model": ErrorOut}, 409: {"model": ErrorOut}},
)
def set_source_state(key: str, body: StateIn, runtime: RuntimeDep, now: NowDep) -> SourceOut:
    """Pause or resume a source. One transaction stores the owner choice, the recomputed
    state and the schedules, so a paused source is not scheduled and a resumed one is, without
    a restart. A run in progress stops after the page it holds."""
    with runtime.db.write() as s:
        source = s.scalars(select(Source).where(Source.key == key)).one_or_none()
        if source is None:
            raise HTTPException(status_code=404, detail=f"no source {key}")
        if source.state in FIXED_STATES:
            raise HTTPException(status_code=409, detail=_reason(source))
        source.owner_state = None if body.state == "active" else "paused"
        source.state, source.state_reason = effective_state(source, runtime.settings)
        s.flush()
        sync_schedules(s, all_schedules(runtime, s), now=now)
        return next(out for out in _source_outs(s, now) if out.key == key)


@router.post(
    "/llm/{backend}/resume",
    operation_id="resumeBackend",
    response_model=GovernorOut,
    responses={404: {"model": ErrorOut}},
)
def resume_backend(backend: str, runtime: RuntimeDep) -> GovernorOut:
    if backend not in {st.backend for st in runtime.governor.status()}:
        raise HTTPException(status_code=404, detail=f"no backend {backend}")
    runtime.governor.resume(backend)
    return governor_out(runtime.governor)
