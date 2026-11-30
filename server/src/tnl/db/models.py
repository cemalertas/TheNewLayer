"""The step 1 schema as SQLAlchemy models.

Columns are NOT NULL unless the type says otherwise. Everything that is specific to SQLite
(the FTS5 index ``items_fts``, the vector index ``item_vec`` and their triggers) lives in the
migration and in ``tnl.db`` / ``tnl.search``, not here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

# Allowed values of the columns that take one of a fixed list.
ROLES = ("technology", "problem", "linking", "attention")
SOURCE_STATES = (
    "active",
    "trial",
    "paused",
    "planned",
    "needs_key",
    "needs_contact",
    "blocked",
    "retired",
)
OWNER_STATES = ("paused", "retired")
SCREEN_PURPOSES = ("screen", "second_read", "audit", "rescreen")
VERDICTS = ("yes", "maybe", "no")
LLM_STATUSES = ("ok", "cached", "limit", "unavailable", "output", "timeout", "refused")
JOB_STATES = ("queued", "leased", "done", "dead")
RUN_OUTCOMES = ("running", "ok", "partial", "failed")
EVIDENCE_KINDS = ("statement", "quantity", "posted_budget", "commitment")
ENTERED_BY = ("system", "owner")

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UtcDateTime(TypeDecorator[datetime]):
    """ISO-8601 UTC text in the database, aware datetimes in Python; naive ones are refused.

    The text has a fixed width (microseconds, ``+00:00``), so it sorts and compares as time.
    """

    impl = String
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"naive datetime refused, use an aware one: {value!r}")
        return value.astimezone(UTC).isoformat(timespec="microseconds")

    def process_result_value(self, value: str | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return datetime.fromisoformat(value).astimezone(UTC)


# A JSON column stores Python None as SQL NULL (not as the JSON text "null").
Json = JSON(none_as_null=True)


def _in(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    quoted = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        _in("role", ROLES, "role"),
        _in("state", SOURCE_STATES, "state"),
        _in("owner_state", OWNER_STATES, "owner_state"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    role: Mapped[str]
    connector: Mapped[str]
    config: Mapped[Any] = mapped_column(Json)
    state: Mapped[str]
    state_reason: Mapped[str | None]
    owner_state: Mapped[str | None]
    interval_s: Mapped[int]
    cursor: Mapped[Any | None] = mapped_column(Json)
    resume: Mapped[Any | None] = mapped_column(Json)
    consecutive_failures: Mapped[int] = mapped_column(default=0, server_default="0")
    last_success_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_error: Mapped[str | None]
    last_error_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    note: Mapped[str] = mapped_column(default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    # Hosts the source's requests go to, written by the registry sync (A7).
    hosts: Mapped[Any] = mapped_column(Json, default=list, server_default=text("'[]'"))


class Item(Base):
    __tablename__ = "items"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))  # first to deliver it
    kind: Mapped[str]
    url: Mapped[str]
    title: Mapped[str]
    body: Mapped[str]
    # Title and body of the newest version, read by the search index only.
    latest_text: Mapped[str | None]
    authors: Mapped[Any] = mapped_column(Json)
    published_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime)
    content_hash: Mapped[str]


class ItemSource(Base):
    """One row per source that delivered the item."""

    __tablename__ = "item_sources"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_item_sources_source_id_external_id"),
    )

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)
    external_id: Mapped[str]
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_hash: Mapped[str]
    raw: Mapped[bytes] = mapped_column(LargeBinary)  # zlib of the JSON record


class ItemId(Base):
    __tablename__ = "item_ids"
    __table_args__ = (UniqueConstraint("scheme", "value", name="uq_item_ids_scheme_value"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    scheme: Mapped[str]
    value: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Link(Base):
    __tablename__ = "links"
    __table_args__ = (
        UniqueConstraint(
            "src_item_id", "rel", "dst_scheme", "dst_value", name="uq_links_src_rel_dst"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    src_item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    rel: Mapped[str]
    dst_scheme: Mapped[str]
    dst_value: Mapped[str]
    dst_item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Observation(Base):
    __tablename__ = "observations"
    __table_args__ = (
        Index("ix_observations_item_kind_observed", "item_id", "kind", "observed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    kind: Mapped[str]
    value_num: Mapped[float | None]
    value: Mapped[Any | None] = mapped_column(Json)
    observed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Trace(Base):
    __tablename__ = "traces"
    __table_args__ = (Index("ix_traces_item_id_id", "item_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    at: Mapped[datetime] = mapped_column(UtcDateTime)
    stage: Mapped[str]
    event: Mapped[str]
    channel: Mapped[str | None]
    detail: Mapped[Any] = mapped_column(Json)
    job_id: Mapped[int | None]
    batch_id: Mapped[int | None]


class ScreenBatch(Base):
    __tablename__ = "screen_batches"
    __table_args__ = (_in("purpose", SCREEN_PURPOSES, "purpose"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    purpose: Mapped[str]
    backend: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    schema_version: Mapped[str]
    seed: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    job_id: Mapped[int | None]
    llm_call_id: Mapped[int | None]


class ScreenBatchItem(Base):
    __tablename__ = "screen_batch_items"

    batch_id: Mapped[int] = mapped_column(ForeignKey("screen_batches.id"), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    position: Mapped[int]


class ScreenResult(Base):
    __tablename__ = "screen_results"
    __table_args__ = (
        UniqueConstraint("batch_id", "item_id", name="uq_screen_results_batch_id_item_id"),
        _in("verdict", VERDICTS, "verdict"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("screen_batches.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    verdict: Mapped[str]
    claim: Mapped[Any] = mapped_column(Json)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class LlmCall(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (_in("status", LLM_STATUSES, "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    backend: Mapped[str]
    model: Mapped[str]
    purpose: Mapped[str]
    prompt_version: Mapped[str]
    cache_key: Mapped[str]
    items: Mapped[int]
    status: Mapped[str]
    latency_s: Mapped[float]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    error: Mapped[str | None]
    started_at: Mapped[datetime] = mapped_column(UtcDateTime)
    reset_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class LlmCache(Base):
    __tablename__ = "llm_cache"

    key: Mapped[str] = mapped_column(primary_key=True)
    response: Mapped[Any] = mapped_column(Json)
    llm_call_id: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class LlmBackendState(Base):
    __tablename__ = "llm_backends"

    backend: Mapped[str] = mapped_column(primary_key=True)
    paused_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    pause_reason: Mapped[str | None]
    manual_resume: Mapped[bool] = mapped_column(default=False, server_default="0")


class WorkJob(Base):
    __tablename__ = "work_queue"
    __table_args__ = (
        _in("state", JOB_STATES, "state"),
        # At most one queued or leased job per dedupe key; finished jobs do not count.
        Index(
            "uq_work_queue_active_dedupe_key",
            "dedupe_key",
            unique=True,
            sqlite_where=text("state IN ('queued', 'leased')"),
            postgresql_where=text("state IN ('queued', 'leased')"),
        ),
        Index("ix_work_queue_state_run_after_priority", "state", "run_after", "priority"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    payload: Mapped[Any] = mapped_column(Json)
    dedupe_key: Mapped[str | None]
    state: Mapped[str]
    priority: Mapped[int] = mapped_column(default=0, server_default="0")
    run_after: Mapped[datetime] = mapped_column(UtcDateTime)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(default=5, server_default="5")
    interrupts: Mapped[int] = mapped_column(default=0, server_default="0")
    deferrals: Mapped[int] = mapped_column(default=0, server_default="0")
    lease_owner: Mapped[str | None]
    lease_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    job_kind: Mapped[str]
    payload: Mapped[Any] = mapped_column(Json)
    interval_s: Mapped[int]
    next_run_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_run_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    enabled: Mapped[bool]


class SourceRun(Base):
    __tablename__ = "source_runs"
    __table_args__ = (_in("outcome", RUN_OUTCOMES, "outcome"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    job_id: Mapped[int | None]
    started_at: Mapped[datetime] = mapped_column(UtcDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    outcome: Mapped[str]
    pages: Mapped[int]
    records_seen: Mapped[int]
    items_new: Mapped[int]
    items_seen_again: Mapped[int]
    versions: Mapped[int]
    rejected: Mapped[int]
    available: Mapped[int | None]
    window_from: Mapped[str | None]  # the old cursor as text
    window_to: Mapped[datetime | None] = mapped_column(UtcDateTime)
    error: Mapped[str | None]
    # Null while running; true only for a run that ended by itself, false for one closed by
    # a pause, a request budget, the page cap, a failure or an interruption (A11).
    complete: Mapped[bool | None]


class RejectedRecord(Base):
    __tablename__ = "rejected_records"
    __table_args__ = (
        UniqueConstraint("source_id", "raw_hash", name="uq_rejected_records_source_id_raw_hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    run_id: Mapped[int | None]
    at: Mapped[datetime] = mapped_column(UtcDateTime)
    reason: Mapped[str]
    raw: Mapped[bytes] = mapped_column(LargeBinary)  # zlib of the JSON record
    # SHA-256 hex of the canonical JSON of the record (keys sorted, compact separators) (A9).
    raw_hash: Mapped[str]
    resolved_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class HttpCache(Base):
    __tablename__ = "http_cache"

    url: Mapped[str] = mapped_column(primary_key=True)
    etag: Mapped[str | None]
    last_modified: Mapped[str | None]
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Embedding(Base):
    """The canonical vector store; ``item_vec`` is an index over it."""

    __tablename__ = "embeddings"

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    model: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[str]
    dim: Mapped[int]
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32
    text_hash: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class EmbedFailure(Base):
    __tablename__ = "embed_failures"

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    model: Mapped[str] = mapped_column(primary_key=True)
    failures: Mapped[int]
    last_failed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    error: Mapped[str]


class DemandEvidence(Base):
    __tablename__ = "demand_evidence"
    __table_args__ = (
        UniqueConstraint(
            "item_id", "kind", "content_hash", name="uq_demand_evidence_item_id_kind_content_hash"
        ),
        _in("kind", EVIDENCE_KINDS, "kind"),
        _in("entered_by", ENTERED_BY, "entered_by"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    kind: Mapped[str]
    quote: Mapped[str]
    url: Mapped[str]
    content_hash: Mapped[str]
    author_key: Mapped[str | None]
    domain: Mapped[str]
    observed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    quantity_value: Mapped[float | None]
    quantity_unit: Mapped[str | None]
    entered_by: Mapped[str]


class MissedItem(Base):
    __tablename__ = "missed_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str]
    scheme: Mapped[str | None]
    value: Mapped[str | None]
    note: Mapped[str]
    noted_at: Mapped[datetime] = mapped_column(UtcDateTime)
    failing_stage: Mapped[str]


class Event(Base):
    __tablename__ = "events"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime)
    type: Mapped[str]
    data: Mapped[Any] = mapped_column(Json)
