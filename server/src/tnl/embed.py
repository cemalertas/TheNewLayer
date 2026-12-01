"""Local embeddings, run as a queue job. There is no "embedded" flag.

What is embedded is the item's own title and abstract (never a model's summary), for the
items of sources with role ``technology`` or ``problem``. An item is *missing* when no
``embeddings`` row exists for it and the embedder's model, so nothing can claim an item is
embedded when it is not: the vector table is the one record.

The vectors are stored in ``embeddings`` (canonical, float32 bytes). ``item_vec`` is an index
over it, kept only where sqlite-vec loads and only for ``EMBED_MODEL``: a vector of any other
model is stored in ``embeddings`` and searched by a scan (``tnl.search``).
``rebuild_vec_index`` brings the index back in line.

Known limits:

* Bodies are cut at 2,000 characters (``EMBED_BODY_CHARS``) and the model reads at most 512
  tokens, so a long abstract is embedded by its start.
* Search is exact over all vectors. That is fine for the first year (about 1.8 million vectors
  at 5,000 a day) and must be revisited before that.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
import logging
import os
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, cast

import numpy as np
from sqlalchemy import CursorResult, exists, func, select, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from tnl import events
from tnl.clock import utcnow
from tnl.db import Database, run_db
from tnl.db.models import Embedding, EmbedFailure, Item, Source, Trace
from tnl.queue import Job
from tnl.worker import Handler, JobControl, RetryLater

log = logging.getLogger(__name__)

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
EMBED_DIM = 384
EMBED_BODY_CHARS = 2000

JOB_KIND = "embed.missing"
EMBED_ROLES = ("technology", "problem")
# An item that failed is passed over for this long, so it cannot hold back the ones behind it.
FAILURE_BACKOFF = timedelta(hours=24)
# What the handler embeds to learn whether the model itself works.
PROBE_TEXT = "Keyword spotting on a Cortex-M4 at 40 microwatts average power"
_ERROR_CHARS = 500


def model_cache_dir() -> Path:
    """Where embedding models are kept. The library default is the temp folder, which gets wiped."""
    override = os.environ.get("TNL_MODEL_CACHE")
    return Path(override) if override else Path.home() / ".cache" / "tnl" / "fastembed"


class Embedder(Protocol):
    model: str
    revision: str
    dim: int

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        """Shape ``(n, dim)``, float32, unit length."""
        ...

    def embed_query(self, text: str) -> np.ndarray:
        """Shape ``(dim,)``."""
        ...


class FastEmbedEmbedder:
    """FastEmbed's ONNX build of ``EMBED_MODEL``; the model is loaded on first use."""

    def __init__(self, model: str = EMBED_MODEL) -> None:
        self.model = model
        self.dim = EMBED_DIM
        self.revision = "fastembed-" + importlib.metadata.version("fastembed")
        self._engine: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._engine is None:
                os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
                from fastembed import TextEmbedding

                self._engine = TextEmbedding(self.model, cache_dir=str(model_cache_dir()))
            return self._engine

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        vectors = np.asarray(list(self._load().embed(list(texts))), dtype=np.float32)
        return _unit(vectors.reshape(len(texts), -1))

    def embed_query(self, text: str) -> np.ndarray:
        vector = np.asarray(next(iter(self._load().query_embed(text))), dtype=np.float32)
        unit: np.ndarray = _unit(vector.reshape(1, -1))[0]
        return unit


def _unit(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    unit: np.ndarray = (vectors / np.where(norms == 0, 1.0, norms)).astype(np.float32)
    return unit


def embedding_text(title: str, body: str) -> str:
    """What is embedded: the title, a blank line, the body cut at ``EMBED_BODY_CHARS``."""
    return f"{title}\n\n{body[:EMBED_BODY_CHARS]}"


@dataclass(frozen=True)
class EmbedStats:
    embedded: int
    failed: int
    remaining: int  # items still missing after the run, those passed over included


def _missing_ids(model: str) -> Any:
    """Ids of the items to embed that have no vector for ``model``."""
    has_vector = exists().where(Embedding.item_id == Item.id, Embedding.model == model)
    return (
        select(Item.id)
        .join(Source, Source.id == Item.source_id)
        .where(Source.role.in_(EMBED_ROLES), ~has_vector)
    )


def missing_count(s: Session, model: str) -> int:
    """How many items have no vector for ``model``."""
    stmt = select(func.count()).select_from(_missing_ids(model).subquery())
    return int(s.scalar(stmt) or 0)


def _next_batch(s: Session, model: str, *, now: datetime, size: int) -> list[tuple[int, str]]:
    """The next ``size`` missing items (oldest id first) as ``(id, text)``, those with a
    failure inside the last 24 hours left out."""
    cooling = exists().where(
        EmbedFailure.item_id == Item.id,
        EmbedFailure.model == model,
        EmbedFailure.last_failed_at > now - FAILURE_BACKOFF,
    )
    has_vector = exists().where(Embedding.item_id == Item.id, Embedding.model == model)
    stmt = (
        select(Item.id, Item.title, Item.body)
        .join(Source, Source.id == Item.source_id)
        .where(Source.role.in_(EMBED_ROLES), ~has_vector, ~cooling)
        .order_by(Item.id)
        .limit(size)
    )
    return [(i, embedding_text(title, body)) for i, title, body in s.execute(stmt)]


def _embed_checked(embedder: Embedder, texts: Sequence[str]) -> np.ndarray:
    vectors = embedder.embed_passages(texts)
    if vectors.shape != (len(texts), embedder.dim):
        raise ValueError(
            f"the embedder returned shape {vectors.shape}, expected {(len(texts), embedder.dim)}"
        )
    if not np.isfinite(vectors).all():
        raise ValueError("the embedder returned a vector with NaN or infinite values")
    return vectors.astype(np.float32, copy=False)


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:_ERROR_CHARS]


def _embed_rows(
    embedder: Embedder, rows: Sequence[tuple[int, str]]
) -> tuple[dict[int, np.ndarray], dict[int, str]]:
    """Embed the batch; if it raises, embed again one item at a time. Returns the vectors of
    the items that worked and the error of each that did not."""
    texts = [value for _, value in rows]
    try:
        vectors = _embed_checked(embedder, texts)
        return {item_id: vectors[n] for n, (item_id, _) in enumerate(rows)}, {}
    except Exception as exc:
        if len(rows) == 1:
            return {}, {rows[0][0]: _describe(exc)}
    done: dict[int, np.ndarray] = {}
    failed: dict[int, str] = {}
    for item_id, value in rows:
        try:
            done[item_id] = _embed_checked(embedder, [value])[0]
        except Exception as exc:
            failed[item_id] = _describe(exc)
    return done, failed


def _ensure_vec_table(s: Session) -> None:
    s.execute(
        text(
            "CREATE VIRTUAL TABLE IF NOT EXISTS item_vec USING vec0("
            f"item_id integer primary key, embedding float[{EMBED_DIM}] distance_metric=cosine)"
        )
    )


def _index(s: Session, item_id: int, vector: bytes) -> None:
    s.execute(text("DELETE FROM item_vec WHERE item_id = :i"), {"i": item_id})
    s.execute(
        text("INSERT INTO item_vec(item_id, embedding) VALUES (:i, :v)"),
        {"i": item_id, "v": vector},
    )


def _trace(
    s: Session,
    item_id: int,
    event: str,
    detail: dict[str, Any],
    *,
    now: datetime,
    job_id: int | None,
) -> None:
    s.add(
        Trace(
            item_id=item_id,
            at=now,
            stage="embed",
            event=event,
            channel=None,
            detail=detail,
            job_id=job_id,
            batch_id=None,
        )
    )


def _store_batch(
    db: Database,
    embedder: Embedder,
    rows: Sequence[tuple[int, str]],
    done: dict[int, np.ndarray],
    failed: dict[int, str],
    *,
    now: datetime,
    job_id: int | None,
) -> None:
    """One transaction for the batch: vectors, index rows, failures and a trace row per item."""
    texts = dict(rows)
    with db.write() as s:
        if db.vec_available:
            _ensure_vec_table(s)
        for item_id, vector in done.items():
            data = vector.astype(np.float32).tobytes()
            stored = s.execute(
                sqlite_insert(Embedding)
                .values(
                    item_id=item_id,
                    model=embedder.model,
                    revision=embedder.revision,
                    dim=embedder.dim,
                    vector=data,
                    text_hash=hashlib.sha256(texts[item_id].encode()).hexdigest(),
                    created_at=now,
                )
                .on_conflict_do_nothing()
            )
            if cast(CursorResult[Any], stored).rowcount == 0:
                continue  # already embedded: keep the first vector and its trace row
            if db.vec_available and embedder.model == EMBED_MODEL:
                _index(s, item_id, data)
            detail = {"model": embedder.model, "revision": embedder.revision, "dim": embedder.dim}
            _trace(s, item_id, "embedded", detail, now=now, job_id=job_id)
        for item_id, error in failed.items():
            s.execute(
                sqlite_insert(EmbedFailure)
                .values(
                    item_id=item_id,
                    model=embedder.model,
                    failures=1,
                    last_failed_at=now,
                    error=error,
                )
                .on_conflict_do_update(
                    index_elements=[EmbedFailure.item_id, EmbedFailure.model],
                    set_={
                        "failures": EmbedFailure.failures + 1,
                        "last_failed_at": now,
                        "error": error,
                    },
                )
            )
            _trace(
                s,
                item_id,
                "failed",
                {"model": embedder.model, "error": error},
                now=now,
                job_id=job_id,
            )


def embed_missing(
    db: Database,
    embedder: Embedder,
    *,
    now: datetime,
    batch: int = 64,
    limit: int = 2000,
    job_id: int | None = None,
    cancel: threading.Event | None = None,
) -> EmbedStats:
    """Embed up to ``limit`` missing items, ``batch`` at a time, one transaction per batch.

    The vectors are computed outside any transaction, so a long embedding never holds the
    write lock. A failed item stays missing and is passed over for 24 hours. Once ``cancel``
    is set no further batch starts; the one in progress is stored whole.
    """
    embedded = failed = taken = 0
    while taken < limit and not (cancel is not None and cancel.is_set()):
        with db.read() as s:
            rows = _next_batch(s, embedder.model, now=now, size=min(batch, limit - taken))
        if not rows:
            break
        taken += len(rows)
        done, errors = _embed_rows(embedder, rows)
        _store_batch(db, embedder, rows, done, errors, now=now, job_id=job_id)
        embedded += len(done)
        failed += len(errors)
    with db.read() as s:
        remaining = missing_count(s, embedder.model)
    return EmbedStats(embedded=embedded, failed=failed, remaining=remaining)


def rebuild_vec_index(db: Database) -> int:
    """Create ``item_vec`` if absent and add every vector it lacks; the rows added.

    Returns 0 without sqlite-vec. The index is only ever derived from ``embeddings`` and holds
    the vectors of ``EMBED_MODEL`` only, one per item.
    """
    if not db.vec_available:
        return 0
    added = 0
    with db.write() as s:
        _ensure_vec_table(s)
        indexed = {int(i) for i in s.scalars(text("SELECT item_id FROM item_vec"))}
        stmt = (
            select(Embedding.item_id, Embedding.vector)
            .where(Embedding.model == EMBED_MODEL, Embedding.dim == EMBED_DIM)
            .order_by(Embedding.item_id)
        )
        for item_id, vector in s.execute(stmt):
            if item_id not in indexed:
                _index(s, item_id, bytes(vector))
                added += 1
    if added:
        log.info("rebuilt %s rows of item_vec from embeddings", added)
    return added


def _work(
    db: Database, embedder: Embedder, job_id: int | None, cancel: threading.Event
) -> EmbedStats:
    """The handler's blocking part. The probe runs first, only when there is work: if the
    model cannot embed one fixed sentence it is broken, and no item is touched. ``cancel``
    stops it between batches."""
    with db.read() as s:
        if missing_count(s, embedder.model) == 0:
            return EmbedStats(embedded=0, failed=0, remaining=0)
    try:
        _embed_checked(embedder, [PROBE_TEXT])
    except Exception as exc:
        raise RuntimeError(f"the embedding model cannot embed the probe sentence: {exc}") from exc
    return embed_missing(db, embedder, now=utcnow(), job_id=job_id, cancel=cancel)


def make_handlers(db: Database, embedder: Embedder) -> dict[str, Handler]:
    """``{"embed.missing": ...}``."""

    def report(stats: EmbedStats, job_id: int) -> None:
        with db.write() as s:
            data = {
                "job_id": job_id,
                "embedded": stats.embedded,
                "failed": stats.failed,
                "remaining": stats.remaining,
            }
            events.emit(s, "embed.progress", data, now=utcnow())

    async def handler(job: Job, control: JobControl) -> None:
        cancel = threading.Event()
        work = asyncio.ensure_future(asyncio.to_thread(_work, db, embedder, job.id, cancel))
        try:
            stats = await asyncio.shield(work)
        except asyncio.CancelledError:
            # Final review, finding 17: no batch starts after the cancel, and the lease is
            # given back only once the batch in progress has been stored and the thread ended.
            cancel.set()
            await asyncio.wait([work])
            if not work.cancelled() and work.exception() is not None:
                log.warning("embed.missing: the cancelled run ended with %r", work.exception())
            raise
        await run_db(lambda: report(stats, job.id))
        log.info(
            "embed.missing: %s embedded, %s failed, %s missing",
            stats.embedded,
            stats.failed,
            stats.remaining,
        )
        if stats.remaining and stats.embedded:
            raise RetryLater(0, f"{stats.remaining} items still missing a vector")

    return {JOB_KIND: handler}


__all__ = [
    "EMBED_BODY_CHARS",
    "EMBED_DIM",
    "EMBED_MODEL",
    "PROBE_TEXT",
    "Embedder",
    "EmbedStats",
    "FastEmbedEmbedder",
    "JOB_KIND",
    "embed_missing",
    "embedding_text",
    "make_handlers",
    "missing_count",
    "model_cache_dir",
    "rebuild_vec_index",
]
