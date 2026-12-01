"""Every request and response body of the API.

A response model lists its fields by name, so what a route returns is what the OpenAPI snapshot
(``server/openapi.json``) says. Timestamps are timezone-aware UTC.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints

Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Role = Literal["technology", "problem", "linking", "attention"]


class ErrorOut(BaseModel):
    detail: str


# --- health ----------------------------------------------------------------------------------


class EmbedderOut(BaseModel):
    model: str
    revision: str
    dim: int
    items_missing: int


class HealthOut(BaseModel):
    versions: dict[str, str]
    sqlite_version: str
    vec_available: bool
    queue: dict[str, dict[str, int]]
    embedder: EmbedderOut
    background: bool


# --- items -----------------------------------------------------------------------------------


class IdOut(BaseModel):
    scheme: str
    value: str


class ItemSummary(BaseModel):
    id: int
    title: str
    kind: str
    role: str
    source_key: str
    url: str
    published_at: datetime | None
    first_seen_at: datetime
    ids: list[IdOut]
    embedded: bool
    screened: bool


class ItemPage(BaseModel):
    items: list[ItemSummary]
    next_before_id: int | None


class SightingOut(BaseModel):
    source_key: str
    first_seen_at: datetime


class ItemDetail(ItemSummary):
    body: str
    authors: list[str]
    sightings: list[SightingOut]


class ObservationOut(BaseModel):
    kind: str
    source_key: str
    value_num: float | None
    value: Any | None
    observed_at: datetime


class LinkOut(BaseModel):
    rel: str
    src_item_id: int
    dst_scheme: str
    dst_value: str
    dst_item_id: int | None
    created_at: datetime


class EvidenceOut(BaseModel):
    kind: str
    quote: str
    url: str
    domain: str
    observed_at: datetime
    quantity_value: float | None
    quantity_unit: str | None
    entered_by: str


class NeighbourOut(BaseModel):
    item_id: int
    title: str
    position: int


class BatchOut(BaseModel):
    batch_id: int
    purpose: str
    backend: str
    model: str
    prompt_version: str
    seed: int
    position: int  # of this item in the batch, from 0
    neighbours: list[NeighbourOut]


class ScreenOut(BaseModel):
    verdict: str
    claim: Any
    at: datetime
    batch: BatchOut


class TraceEventOut(BaseModel):
    at: datetime
    stage: str
    event: str
    channel: str | None
    detail: Any
    job_id: int | None
    batch_id: int | None


class StatusOut(BaseModel):
    ingested: bool
    embedded: bool
    screened: bool
    shown: bool
    fell_out_at: Literal["screen", "show"] | None
    explanation: str


class TraceOut(BaseModel):
    item: ItemSummary
    ids: list[IdOut]
    sightings: list[SightingOut]
    versions: list[ObservationOut]
    observations: list[ObservationOut]
    links_out: list[LinkOut]
    links_in: list[LinkOut]
    evidence: list[EvidenceOut]
    screens: list[ScreenOut]
    events: list[TraceEventOut]
    status: StatusOut


class WhyNotIn(BaseModel):
    reference: Reference


class CandidateOut(BaseModel):
    item_id: int
    title: str


class WhyNotOut(BaseModel):
    outcome: Literal["found", "candidates", "not_ingested"]
    parsed: list[IdOut]
    traces: list[TraceOut]
    candidates: list[CandidateOut]
    reasons: list[str]
    mentioned_by: list[CandidateOut]


class MissedIn(BaseModel):
    reference: Reference
    note: Annotated[str, StringConstraints(max_length=4000)] = ""


class MissedOut(BaseModel):
    id: int


# --- search ----------------------------------------------------------------------------------


class SearchHitOut(BaseModel):
    item: ItemSummary
    score: float
    keyword_rank: int | None
    vector_rank: int | None


class SearchOut(BaseModel):
    hits: list[SearchHitOut]
    vector_used: bool
    note: str | None


# --- sources and the governor ----------------------------------------------------------------


class RunOut(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime | None
    outcome: str
    complete: bool | None
    pages: int
    items_new: int
    items_seen_again: int
    versions: int
    rejected: int
    error: str | None


class GapOut(BaseModel):
    start: datetime
    end: datetime


class SourceOut(BaseModel):
    key: str
    name: str
    role: str
    connector: str
    state: str
    state_reason: str | None
    owner_state: str | None
    note: str
    interval_s: int
    next_run_at: datetime | None  # None while the source has no enabled schedule
    last_success_at: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    failure_streak: int
    items_total: int  # counted from item_sources: a source is credited for a shared item
    items_24h: int
    rejected_unresolved: int
    last_run: RunOut | None
    coverage_gaps: list[GapOut]


class DeadJobOut(BaseModel):
    id: int
    kind: str
    attempts: int
    last_error: str | None
    finished_at: datetime | None


class BacklogOut(BaseModel):
    queue: dict[str, dict[str, int]]
    dead_jobs: list[DeadJobOut]
    unembedded: int
    unscreened: int


class BackendOut(BaseModel):
    backend: str
    enabled: bool
    scheduled_allowed: bool
    calls_today: int
    items_today: int
    daily_calls: int | None
    daily_items: int | None
    hours: tuple[int, int] | None
    paused_until: datetime | None
    manual_resume: bool
    reason: str | None


class GovernorOut(BaseModel):
    backends: list[BackendOut]


class SourcesOut(BaseModel):
    sources: list[SourceOut]
    backlog: BacklogOut
    governor: GovernorOut


class RunStartedOut(BaseModel):
    job_id: int
    already_active: bool


class StateIn(BaseModel):
    state: Literal["active", "paused"]
