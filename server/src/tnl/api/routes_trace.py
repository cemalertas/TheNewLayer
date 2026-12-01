"""The decision trace of an item, "Why not?" and the missed-item log."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal, cast

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from tnl.api.deps import NowDep, RuntimeDep
from tnl.api.routes_items import summaries
from tnl.api.schemas import (
    BatchOut,
    CandidateOut,
    ErrorOut,
    EvidenceOut,
    IdOut,
    LinkOut,
    MissedIn,
    MissedOut,
    NeighbourOut,
    ObservationOut,
    ScreenOut,
    SightingOut,
    StatusOut,
    TraceEventOut,
    TraceOut,
    WhyNotIn,
    WhyNotOut,
)
from tnl.db.models import Observation, Source
from tnl.trace import TraceView, build_trace, record_missed, why_not

router = APIRouter(prefix="/api", tags=["trace"])


def _observations(s: Session, rows: Sequence[Observation]) -> list[ObservationOut]:
    keys = dict(s.execute(select(Source.id, Source.key)).all())
    return [
        ObservationOut(
            kind=o.kind,
            source_key=str(keys.get(o.source_id, "")),
            value_num=o.value_num,
            value=o.value,
            observed_at=o.observed_at,
        )
        for o in rows
    ]


def trace_out(s: Session, view: TraceView) -> TraceOut:
    """Serialise a trace inside the session that built it (the rows are read here)."""
    summary = summaries(s, [view.item.id])[view.item.id]

    def link(row: Any) -> LinkOut:
        return LinkOut(
            rel=row.rel,
            src_item_id=row.src_item_id,
            dst_scheme=row.dst_scheme,
            dst_value=row.dst_value,
            dst_item_id=row.dst_item_id,
            created_at=row.created_at,
        )

    status = view.status
    return TraceOut(
        item=summary,
        ids=[IdOut(scheme=scheme, value=value) for scheme, value in view.ids],
        sightings=[SightingOut(source_key=key, first_seen_at=at) for key, at in view.sightings],
        versions=_observations(s, view.versions),
        observations=_observations(s, view.observations),
        links_out=[link(row) for row in view.links_out],
        links_in=[link(row) for row in view.links_in],
        evidence=[
            EvidenceOut(
                kind=e.kind,
                quote=e.quote,
                url=e.url,
                domain=e.domain,
                observed_at=e.observed_at,
                quantity_value=e.quantity_value,
                quantity_unit=e.quantity_unit,
                entered_by=e.entered_by,
            )
            for e in view.evidence
        ],
        screens=[
            ScreenOut(
                verdict=screen.verdict,
                claim=screen.claim,
                at=screen.at,
                batch=BatchOut(
                    batch_id=screen.batch.batch_id,
                    purpose=screen.batch.purpose,
                    backend=screen.batch.backend,
                    model=screen.batch.model,
                    prompt_version=screen.batch.prompt_version,
                    seed=screen.batch.seed,
                    position=screen.batch.position,
                    neighbours=[
                        NeighbourOut(item_id=item_id, title=title, position=position)
                        for item_id, title, position in screen.batch.neighbours
                    ],
                ),
            )
            for screen in view.screens
        ],
        events=[
            TraceEventOut(
                at=t.at,
                stage=t.stage,
                event=t.event,
                channel=t.channel,
                detail=t.detail,
                job_id=t.job_id,
                batch_id=t.batch_id,
            )
            for t in view.events
        ],
        status=StatusOut(
            ingested=status.ingested,
            embedded=status.embedded,
            screened=status.screened,
            shown=status.shown,
            fell_out_at=cast(Literal["screen", "show"] | None, status.fell_out_at),
            explanation=status.explanation,
        ),
    )


@router.get(
    "/items/{item_id}/trace",
    operation_id="getItemTrace",
    response_model=TraceOut,
    responses={404: {"model": ErrorOut}},
)
def get_item_trace(item_id: int, runtime: RuntimeDep) -> TraceOut:
    with runtime.db.read() as s:
        try:
            view = build_trace(s, item_id)
        except LookupError:
            raise HTTPException(status_code=404, detail=f"no item {item_id}") from None
        return trace_out(s, view)


@router.post("/why-not", operation_id="whyNot", response_model=WhyNotOut)
def post_why_not(body: WhyNotIn, runtime: RuntimeDep, now: NowDep) -> WhyNotOut:
    """Whether a pasted reference is stored and, if not, what local data says about why.
    Nothing is fetched."""
    with runtime.db.read() as s:
        result = why_not(runtime.db, s, body.reference, now=now)
        return WhyNotOut(
            outcome=cast(Literal["found", "candidates", "not_ingested"], result.outcome),
            parsed=[IdOut(scheme=scheme, value=value) for scheme, value in result.parsed],
            traces=[trace_out(s, view) for view in result.traces],
            candidates=[CandidateOut(item_id=i, title=t) for i, t in result.candidates],
            reasons=list(result.reasons),
            mentioned_by=[CandidateOut(item_id=i, title=t) for i, t in result.mentioned_by],
        )


@router.post("/missed", operation_id="recordMissed", response_model=MissedOut)
def post_missed(body: MissedIn, runtime: RuntimeDep, now: NowDep) -> MissedOut:
    with runtime.db.write() as s:
        return MissedOut(id=record_missed(s, body.reference, body.note, now=now))
