"""The step 1 schema: sources, items, the work queue and everything the spine writes.

Revision ID: 0001
Revises:
Create Date: 2026-11-30

Written by hand from ``tnl.db.models`` (datetime columns are ISO-8601 UTC text, ``UtcDateTime``
there). The two virtual tables, ``items_fts`` and ``item_vec``, are raw SQL: Alembic does not
know them.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FTS_TOKENIZER = "porter unicode61 remove_diacritics 2"
VEC_DIM = 384


def _vec_loaded(bind: sa.Connection) -> bool:
    try:
        bind.exec_driver_sql("SELECT vec_version()")
    except sa.exc.OperationalError:
        return False
    return True


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("at", sa.String(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("data", sa.JSON(none_as_null=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "http_cache",
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("etag", sa.String(), nullable=True),
        sa.Column("last_modified", sa.String(), nullable=True),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("url", name=op.f("pk_http_cache")),
    )
    op.create_table(
        "llm_backends",
        sa.Column("backend", sa.String(), nullable=False),
        sa.Column("paused_until", sa.String(), nullable=True),
        sa.Column("pause_reason", sa.String(), nullable=True),
        sa.Column("manual_resume", sa.Boolean(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("backend", name=op.f("pk_llm_backends")),
    )
    op.create_table(
        "llm_cache",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("response", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("llm_call_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_llm_cache")),
    )
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("backend", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("cache_key", sa.String(), nullable=False),
        sa.Column("items", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("latency_s", sa.Double(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("started_at", sa.String(), nullable=False),
        sa.Column("reset_at", sa.String(), nullable=True),
        sa.CheckConstraint(
            "status IN ('ok', 'cached', 'limit', 'unavailable', 'output', 'timeout', 'refused')",
            name=op.f("ck_llm_calls_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_calls")),
    )
    op.create_table(
        "missed_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(), nullable=False),
        sa.Column("scheme", sa.String(), nullable=True),
        sa.Column("value", sa.String(), nullable=True),
        sa.Column("note", sa.String(), nullable=False),
        sa.Column("noted_at", sa.String(), nullable=False),
        sa.Column("failing_stage", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_missed_items")),
    )
    op.create_table(
        "schedules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("job_kind", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("interval_s", sa.Integer(), nullable=False),
        sa.Column("next_run_at", sa.String(), nullable=False),
        sa.Column("last_run_at", sa.String(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_schedules")),
        sa.UniqueConstraint("key", name=op.f("uq_schedules_key")),
    )
    op.create_table(
        "screen_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("backend", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("llm_call_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('screen', 'second_read', 'audit', 'rescreen')",
            name=op.f("ck_screen_batches_purpose"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_screen_batches")),
    )
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("connector", sa.String(), nullable=False),
        sa.Column("config", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("state_reason", sa.String(), nullable=True),
        sa.Column("owner_state", sa.String(), nullable=True),
        sa.Column("interval_s", sa.Integer(), nullable=False),
        sa.Column("cursor", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("resume", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_success_at", sa.String(), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("last_error_at", sa.String(), nullable=True),
        sa.Column("note", sa.String(), server_default="", nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column(
            "hosts", sa.JSON(none_as_null=True), server_default=sa.text("'[]'"), nullable=False
        ),
        sa.CheckConstraint(
            "owner_state IN ('paused', 'retired')", name=op.f("ck_sources_owner_state")
        ),
        sa.CheckConstraint(
            "role IN ('technology', 'problem', 'linking', 'attention')",
            name=op.f("ck_sources_role"),
        ),
        sa.CheckConstraint(
            "state IN ('active', 'trial', 'paused', 'planned', 'needs_key', "
            "'needs_contact', 'blocked', 'retired')",
            name=op.f("ck_sources_state"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
        sa.UniqueConstraint("key", name=op.f("uq_sources_key")),
    )
    op.create_table(
        "work_queue",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("dedupe_key", sa.String(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
        sa.Column("run_after", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column("interrupts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("deferrals", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lease_owner", sa.String(), nullable=True),
        sa.Column("lease_until", sa.String(), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("started_at", sa.String(), nullable=True),
        sa.Column("finished_at", sa.String(), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued', 'leased', 'done', 'dead')", name=op.f("ck_work_queue_state")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_queue")),
    )
    op.create_index(
        "ix_work_queue_state_run_after_priority",
        "work_queue",
        ["state", "run_after", "priority"],
        unique=False,
    )
    op.create_index(
        "uq_work_queue_active_dedupe_key",
        "work_queue",
        ["dedupe_key"],
        unique=True,
        sqlite_where=sa.text("state IN ('queued', 'leased')"),
        postgresql_where=sa.text("state IN ('queued', 'leased')"),
    )
    op.create_table(
        "items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("latest_text", sa.String(), nullable=True),
        sa.Column("authors", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("published_at", sa.String(), nullable=True),
        sa.Column("first_seen_at", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_items_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
    )
    op.create_table(
        "rejected_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("at", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("raw", sa.LargeBinary(), nullable=False),
        sa.Column("raw_hash", sa.String(), nullable=False),
        sa.Column("resolved_at", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_rejected_records_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rejected_records")),
        sa.UniqueConstraint("source_id", "raw_hash", name="uq_rejected_records_source_id_raw_hash"),
    )
    op.create_table(
        "source_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.String(), nullable=False),
        sa.Column("finished_at", sa.String(), nullable=True),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("records_seen", sa.Integer(), nullable=False),
        sa.Column("items_new", sa.Integer(), nullable=False),
        sa.Column("items_seen_again", sa.Integer(), nullable=False),
        sa.Column("versions", sa.Integer(), nullable=False),
        sa.Column("rejected", sa.Integer(), nullable=False),
        sa.Column("available", sa.Integer(), nullable=True),
        sa.Column("window_from", sa.String(), nullable=True),
        sa.Column("window_to", sa.String(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("complete", sa.Boolean(), nullable=True),
        sa.CheckConstraint(
            "outcome IN ('running', 'ok', 'partial', 'failed')", name=op.f("ck_source_runs_outcome")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_source_runs_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_runs")),
    )
    op.create_table(
        "demand_evidence",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("quote", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(), nullable=False),
        sa.Column("author_key", sa.String(), nullable=True),
        sa.Column("domain", sa.String(), nullable=False),
        sa.Column("observed_at", sa.String(), nullable=False),
        sa.Column("quantity_value", sa.Double(), nullable=True),
        sa.Column("quantity_unit", sa.String(), nullable=True),
        sa.Column("entered_by", sa.String(), nullable=False),
        sa.CheckConstraint(
            "entered_by IN ('system', 'owner')", name=op.f("ck_demand_evidence_entered_by")
        ),
        sa.CheckConstraint(
            "kind IN ('statement', 'quantity', 'posted_budget', 'commitment')",
            name=op.f("ck_demand_evidence_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_demand_evidence_item_id_items")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demand_evidence")),
        sa.UniqueConstraint(
            "item_id", "kind", "content_hash", name="uq_demand_evidence_item_id_kind_content_hash"
        ),
    )
    op.create_table(
        "embed_failures",
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("last_failed_at", sa.String(), nullable=False),
        sa.Column("error", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_embed_failures_item_id_items")
        ),
        sa.PrimaryKeyConstraint("item_id", "model", name=op.f("pk_embed_failures")),
    )
    op.create_table(
        "embeddings",
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("revision", sa.String(), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("text_hash", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_embeddings_item_id_items")
        ),
        sa.PrimaryKeyConstraint("item_id", "model", name=op.f("pk_embeddings")),
    )
    op.create_table(
        "item_ids",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("scheme", sa.String(), nullable=False),
        sa.Column("value", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_item_ids_item_id_items")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item_ids")),
        sa.UniqueConstraint("scheme", "value", name="uq_item_ids_scheme_value"),
    )
    op.create_table(
        "item_sources",
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("first_seen_at", sa.String(), nullable=False),
        sa.Column("last_hash", sa.String(), nullable=False),
        sa.Column("raw", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_item_sources_item_id_items")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_item_sources_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("item_id", "source_id", name=op.f("pk_item_sources")),
        sa.UniqueConstraint(
            "source_id", "external_id", name="uq_item_sources_source_id_external_id"
        ),
    )
    op.create_table(
        "links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("src_item_id", sa.Integer(), nullable=False),
        sa.Column("rel", sa.String(), nullable=False),
        sa.Column("dst_scheme", sa.String(), nullable=False),
        sa.Column("dst_value", sa.String(), nullable=False),
        sa.Column("dst_item_id", sa.Integer(), nullable=True),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["dst_item_id"], ["items.id"], name=op.f("fk_links_dst_item_id_items")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_links_source_id_sources")
        ),
        sa.ForeignKeyConstraint(
            ["src_item_id"], ["items.id"], name=op.f("fk_links_src_item_id_items")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_links")),
        sa.UniqueConstraint(
            "src_item_id", "rel", "dst_scheme", "dst_value", name="uq_links_src_rel_dst"
        ),
    )
    op.create_table(
        "observations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("value_num", sa.Double(), nullable=True),
        sa.Column("value", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("observed_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_observations_item_id_items")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_observations_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observations")),
    )
    op.create_index(
        "ix_observations_item_kind_observed",
        "observations",
        ["item_id", "kind", "observed_at"],
        unique=False,
    )
    op.create_table(
        "screen_batch_items",
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["screen_batches.id"],
            name=op.f("fk_screen_batch_items_batch_id_screen_batches"),
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_screen_batch_items_item_id_items")
        ),
        sa.PrimaryKeyConstraint("batch_id", "item_id", name=op.f("pk_screen_batch_items")),
    )
    op.create_table(
        "screen_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("claim", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.CheckConstraint(
            "verdict IN ('yes', 'maybe', 'no')", name=op.f("ck_screen_results_verdict")
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["screen_batches.id"],
            name=op.f("fk_screen_results_batch_id_screen_batches"),
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_screen_results_item_id_items")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_screen_results")),
        sa.UniqueConstraint("batch_id", "item_id", name="uq_screen_results_batch_id_item_id"),
    )
    op.create_table(
        "traces",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("at", sa.String(), nullable=False),
        sa.Column("stage", sa.String(), nullable=False),
        sa.Column("event", sa.String(), nullable=False),
        sa.Column("channel", sa.String(), nullable=True),
        sa.Column("detail", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("batch_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_traces_item_id_items")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_traces")),
    )
    op.create_index("ix_traces_item_id_id", "traces", ["item_id", "id"], unique=False)

    # Full-text index over items. External content: the text stays in ``items``; the triggers
    # keep the index in step.
    op.execute(
        "CREATE VIRTUAL TABLE items_fts USING fts5("
        "title, body, latest_text, content='items', content_rowid='id', "
        f"tokenize='{FTS_TOKENIZER}')"
    )
    op.execute(
        "CREATE TRIGGER items_fts_insert AFTER INSERT ON items BEGIN "
        "INSERT INTO items_fts(rowid, title, body, latest_text) "
        "VALUES (new.id, new.title, new.body, new.latest_text); END"
    )
    op.execute(
        "CREATE TRIGGER items_fts_delete AFTER DELETE ON items BEGIN "
        "INSERT INTO items_fts(items_fts, rowid, title, body, latest_text) "
        "VALUES ('delete', old.id, old.title, old.body, old.latest_text); END"
    )
    op.execute(
        "CREATE TRIGGER items_fts_update AFTER UPDATE OF title, body, latest_text ON items BEGIN "
        "INSERT INTO items_fts(items_fts, rowid, title, body, latest_text) "
        "VALUES ('delete', old.id, old.title, old.body, old.latest_text); "
        "INSERT INTO items_fts(rowid, title, body, latest_text) "
        "VALUES (new.id, new.title, new.body, new.latest_text); END"
    )

    # Vector index over ``embeddings`` (the canonical store), only where sqlite-vec loaded.
    if _vec_loaded(op.get_bind()):
        op.execute(
            "CREATE VIRTUAL TABLE item_vec USING vec0("
            f"item_id integer primary key, embedding float[{VEC_DIM}] distance_metric=cosine)"
        )


def downgrade() -> None:
    if _vec_loaded(op.get_bind()):
        op.execute("DROP TABLE IF EXISTS item_vec")
    op.execute("DROP TRIGGER IF EXISTS items_fts_update")
    op.execute("DROP TRIGGER IF EXISTS items_fts_delete")
    op.execute("DROP TRIGGER IF EXISTS items_fts_insert")
    op.execute("DROP TABLE IF EXISTS items_fts")
    op.drop_index("ix_traces_item_id_id", table_name="traces")
    op.drop_table("traces")
    op.drop_table("screen_results")
    op.drop_table("screen_batch_items")
    op.drop_index("ix_observations_item_kind_observed", table_name="observations")
    op.drop_table("observations")
    op.drop_table("links")
    op.drop_table("item_sources")
    op.drop_table("item_ids")
    op.drop_table("embeddings")
    op.drop_table("embed_failures")
    op.drop_table("demand_evidence")
    op.drop_table("source_runs")
    op.drop_table("rejected_records")
    op.drop_table("items")
    op.drop_index(
        "uq_work_queue_active_dedupe_key",
        table_name="work_queue",
        sqlite_where=sa.text("state IN ('queued', 'leased')"),
        postgresql_where=sa.text("state IN ('queued', 'leased')"),
    )
    op.drop_index("ix_work_queue_state_run_after_priority", table_name="work_queue")
    op.drop_table("work_queue")
    op.drop_table("sources")
    op.drop_table("screen_batches")
    op.drop_table("schedules")
    op.drop_table("missed_items")
    op.drop_table("llm_calls")
    op.drop_table("llm_cache")
    op.drop_table("llm_backends")
    op.drop_table("http_cache")
    op.drop_table("events")
