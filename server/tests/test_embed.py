"""Local embeddings as a queue job: what is embedded, what is missing, what a failure leaves."""

from __future__ import annotations

import asyncio
import hashlib
import os
import threading
from collections.abc import AsyncIterator, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from sqlalchemy import func, select, text

from tests.conftest import NOW
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.db import Database
from tnl.db.migrate import upgrade
from tnl.db.models import Embedding, EmbedFailure, Item, Source, Trace, WorkJob
from tnl.embed import (
    EMBED_BODY_CHARS,
    EMBED_DIM,
    EMBED_MODEL,
    PROBE_TEXT,
    EmbedStats,
    FastEmbedEmbedder,
    embed_missing,
    embedding_text,
    make_handlers,
    missing_count,
    model_cache_dir,
    rebuild_vec_index,
)
from tnl.fetch.client import Fetcher
from tnl.ingest import Page, RawRecord
from tnl.queue import Job, enqueue
from tnl.runtime import all_schedules, build_runtime
from tnl.worker import RetryLater

# The fake carries the real model name: ``item_vec`` indexes ``EMBED_MODEL`` only, and these
# tests must keep exercising the index.
FAKE = EMBED_MODEL


class FakeEmbedder:
    """Hashes each text to a unit vector; raises for any text holding a marker of ``fail_on``."""

    model = FAKE
    revision = "fake-1"
    dim = EMBED_DIM

    def __init__(self, fail_on: Collection[str] = ()) -> None:
        self.fail_on = tuple(fail_on)
        self.batches: list[list[str]] = []

    def _vector(self, value: str) -> np.ndarray:
        seed = int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big")
        raw = np.random.default_rng(seed).normal(size=self.dim).astype(np.float32)
        return raw / np.linalg.norm(raw)

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        self.batches.append(list(texts))
        for value in texts:
            if any(marker in value for marker in self.fail_on):
                raise RuntimeError(f"cannot embed {value[:20]!r}")
        return np.stack([self._vector(value) for value in texts]).astype(np.float32)

    def embed_query(self, value: str) -> np.ndarray:
        return self._vector(value)


def _add_source(db: Database, key: str, role: str) -> int:
    with db.write() as s:
        row = Source(
            key=key,
            name=key,
            role=role,
            connector="fake",
            config={},
            state="active",
            interval_s=3600,
            created_at=NOW,
            hosts=["example.org"],
        )
        s.add(row)
        s.flush()
        return row.id


def _add_items(
    db: Database, source_id: int, count: int, *, prefix: str = "item", start: int = 0
) -> list[int]:
    with db.write() as s:
        rows = [
            Item(
                source_id=source_id,
                kind="note",
                url=f"https://example.org/{prefix}/{n}",
                title=f"{prefix} {n:03d}",
                body=f"Abstract of {prefix} {n:03d}",
                latest_text=None,
                authors=[],
                published_at=None,
                first_seen_at=NOW,
                content_hash=f"h-{prefix}-{n}",
            )
            for n in range(start, start + count)
        ]
        s.add_all(rows)
        s.flush()
        return [row.id for row in rows]


def _vectors(db: Database) -> dict[int, Embedding]:
    with db.read() as s:
        rows = list(s.scalars(select(Embedding)))
        s.expunge_all()
    return {row.item_id: row for row in rows}


def _traces(db: Database, event: str | None = None) -> list[Trace]:
    with db.read() as s:
        stmt = select(Trace).where(Trace.stage == "embed").order_by(Trace.id)
        if event is not None:
            stmt = stmt.where(Trace.event == event)
        rows = list(s.scalars(stmt))
        s.expunge_all()
    return rows


def _vec_rows(db: Database) -> int:
    with db.read() as s:
        return int(s.scalar(text("SELECT count(*) FROM item_vec")) or 0)


def _run(db: Database, embedder: FakeEmbedder, **options: Any) -> EmbedStats:
    return embed_missing(db, embedder, now=NOW, **options)


def _missing(db: Database, model: str = FAKE) -> int:
    with db.read() as s:
        return missing_count(s, model)


def test_embedding_text_is_title_then_body_cut_at_2000() -> None:
    body = "x" * 2500
    value = embedding_text("A title", body)
    assert value == "A title\n\n" + "x" * EMBED_BODY_CHARS
    assert EMBED_BODY_CHARS == 2000
    assert embedding_text("Only a title", "") == "Only a title\n\n"


def test_missing_items_get_vectors_and_trace_rows(db: Database) -> None:
    ids = _add_items(db, _add_source(db, "tech", "technology"), 5)
    stats = _run(db, FakeEmbedder())
    assert stats == EmbedStats(embedded=5, failed=0, remaining=0)

    stored = _vectors(db)
    assert set(stored) == set(ids)
    sample = stored[ids[0]]
    assert (sample.model, sample.revision, sample.dim) == (FAKE, "fake-1", EMBED_DIM)
    assert len(sample.vector) == EMBED_DIM * 4
    with db.read() as s:
        item = s.get(Item, ids[0])
        assert item is not None
        expected = hashlib.sha256(embedding_text(item.title, item.body).encode()).hexdigest()
    assert sample.text_hash == expected
    assert sample.created_at == NOW

    traces = _traces(db)
    assert sorted(t.item_id for t in traces) == sorted(ids)
    assert {(t.stage, t.event) for t in traces} == {("embed", "embedded")}
    if db.vec_available:
        assert _vec_rows(db) == 5


def test_embedding_text_is_what_the_embedder_receives(db: Database) -> None:
    ids = _add_items(db, _add_source(db, "tech", "technology"), 1)
    embedder = FakeEmbedder()
    _run(db, embedder)
    with db.read() as s:
        item = s.get(Item, ids[0])
        assert item is not None
        assert embedder.batches == [[embedding_text(item.title, item.body)]]


def test_attention_items_are_not_embedded(db: Database) -> None:
    tech = _add_items(db, _add_source(db, "tech", "technology"), 2, prefix="tech")
    problem = _add_items(db, _add_source(db, "prob", "problem"), 2, prefix="prob")
    linking = _add_items(db, _add_source(db, "link", "linking"), 1, prefix="link")
    attention = _add_items(db, _add_source(db, "hn", "attention"), 3, prefix="hn")
    stats = _run(db, FakeEmbedder())
    assert stats.embedded == len(tech) + len(problem)
    assert set(_vectors(db)) == set(tech) | set(problem)
    assert not set(_vectors(db)) & (set(attention) | set(linking))
    assert _missing(db) == 0


def test_second_run_embeds_nothing(db: Database) -> None:
    _add_items(db, _add_source(db, "tech", "technology"), 4)
    embedder = FakeEmbedder()
    assert _run(db, embedder).embedded == 4
    calls = len(embedder.batches)
    assert _run(db, embedder) == EmbedStats(embedded=0, failed=0, remaining=0)
    assert len(embedder.batches) == calls
    assert len(_traces(db)) == 4


def test_a_new_model_makes_every_item_missing_again(db: Database) -> None:
    _add_items(db, _add_source(db, "tech", "technology"), 3)
    _run(db, FakeEmbedder())
    assert _missing(db, FAKE) == 0
    assert _missing(db, "another-model") == 3


def test_embed_failure_leaves_items_missing_not_marked(db: Database) -> None:
    ids = _add_items(db, _add_source(db, "tech", "technology"), 6)
    bad = ids[3]  # in the second batch of three
    embedder = FakeEmbedder(fail_on=["item 003"])
    stats = _run(db, embedder, batch=3)
    assert stats == EmbedStats(embedded=5, failed=1, remaining=1)

    assert set(_vectors(db)) == set(ids) - {bad}
    failed = _traces(db, "failed")
    assert [t.item_id for t in failed] == [bad]
    assert "cannot embed" in failed[0].detail["error"]
    assert len(_traces(db, "embedded")) == 5
    with db.read() as s:
        row = s.get(EmbedFailure, (bad, FAKE))
        assert row is not None
        assert (row.failures, row.last_failed_at) == (1, NOW)
        assert "cannot embed" in row.error
        assert s.scalar(select(func.count()).select_from(EmbedFailure)) == 1
    assert _missing(db) == 1
    if db.vec_available:
        assert _vec_rows(db) == 5


def test_a_failing_batch_is_embedded_again_one_item_at_a_time(db: Database) -> None:
    _add_items(db, _add_source(db, "tech", "technology"), 4)
    embedder = FakeEmbedder(fail_on=["item 001"])
    _run(db, embedder, batch=4)
    assert [len(b) for b in embedder.batches] == [4, 1, 1, 1, 1]


def test_a_second_failure_counts_and_keeps_the_item_missing(db: Database) -> None:
    ids = _add_items(db, _add_source(db, "tech", "technology"), 2)
    embedder = FakeEmbedder(fail_on=["item 000"])
    _run(db, embedder)
    assert _run(db, embedder).failed == 0  # inside 24 hours it is passed over
    later = NOW + timedelta(hours=25)
    stats = embed_missing(db, embedder, now=later)
    assert stats.failed == 1
    with db.read() as s:
        row = s.get(EmbedFailure, (ids[0], FAKE))
        assert row is not None
        assert (row.failures, row.last_failed_at) == (2, later)
    assert len(_traces(db, "failed")) == 2


def test_failed_items_do_not_block_the_items_behind_them(db: Database) -> None:
    source = _add_source(db, "tech", "technology")
    bad = _add_items(db, source, 5, prefix="bad")
    good = _add_items(db, source, 3, prefix="good")
    embedder = FakeEmbedder(fail_on=["bad "])

    first = _run(db, embedder, limit=5)
    assert (first.embedded, first.failed) == (0, 5)
    assert not _vectors(db)

    second = _run(db, embedder, limit=5)
    assert (second.embedded, second.failed) == (3, 0)
    assert set(_vectors(db)) == set(good)
    assert set(bad).isdisjoint(_vectors(db))


def test_limit_reports_what_remains(db: Database) -> None:
    _add_items(db, _add_source(db, "tech", "technology"), 10)
    stats = _run(db, FakeEmbedder(), batch=3, limit=4)
    assert stats == EmbedStats(embedded=4, failed=0, remaining=6)
    assert _run(db, FakeEmbedder()) == EmbedStats(embedded=6, failed=0, remaining=0)


def test_vectors_are_unit_length_float32(db: Database) -> None:
    _add_items(db, _add_source(db, "tech", "technology"), 3)
    _run(db, FakeEmbedder())
    for row in _vectors(db).values():
        vector = np.frombuffer(row.vector, dtype=np.float32)
        assert vector.shape == (EMBED_DIM,)
        assert float(np.linalg.norm(vector)) == pytest.approx(1.0, abs=1e-5)


def test_a_vector_of_the_wrong_shape_is_a_failure_not_a_row(db: Database) -> None:
    class Short(FakeEmbedder):
        def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
            return np.ones((len(texts), 3), dtype=np.float32)

    ids = _add_items(db, _add_source(db, "tech", "technology"), 2)
    stats = _run(db, Short())
    assert (stats.embedded, stats.failed) == (0, 2)
    assert not _vectors(db)
    assert {t.item_id for t in _traces(db, "failed")} == set(ids)


def test_without_vec_only_the_canonical_table_is_written(tmp_path: Path) -> None:
    plain = Database(tmp_path / "plain.db", load_vec=False)
    try:
        upgrade(plain)
        assert not plain.vec_available
        _add_items(plain, _add_source(plain, "tech", "technology"), 3)
        assert _run(plain, FakeEmbedder()).embedded == 3
        assert len(_vectors(plain)) == 3
        with plain.read() as s:
            tables = set(s.scalars(text("SELECT name FROM sqlite_master")))
        assert "item_vec" not in tables
        assert rebuild_vec_index(plain) == 0
    finally:
        plain.dispose()


def test_vec_index_is_rebuilt_from_the_canonical_table(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    plain = Database(path, load_vec=False)
    try:
        upgrade(plain)
        ids = _add_items(plain, _add_source(plain, "tech", "technology"), 4)
        _run(plain, FakeEmbedder())
        canonical = {i: row.vector for i, row in _vectors(plain).items()}
    finally:
        plain.dispose()

    full = Database(path)
    try:
        if not full.vec_available:
            pytest.skip("sqlite-vec does not load on this machine")
        with full.read() as s:
            tables = set(s.scalars(text("SELECT name FROM sqlite_master")))
        assert "item_vec" not in tables
        assert rebuild_vec_index(full) == 4
        assert rebuild_vec_index(full) == 0  # only what is lacking is added
        assert _vec_rows(full) == 4
        with full.read() as s:
            rows = {
                int(i): bytes(v)
                for i, v in s.execute(text("SELECT item_id, embedding FROM item_vec"))
            }
        assert rows == {i: canonical[i] for i in ids}
    finally:
        full.dispose()


def test_a_new_embedding_reaches_the_index_of_a_database_without_the_table(
    tmp_path: Path,
) -> None:
    path = tmp_path / "tnl.db"
    plain = Database(path, load_vec=False)
    try:
        upgrade(plain)
    finally:
        plain.dispose()
    full = Database(path)
    try:
        if not full.vec_available:
            pytest.skip("sqlite-vec does not load on this machine")
        _add_items(full, _add_source(full, "tech", "technology"), 2)
        assert _run(full, FakeEmbedder()).embedded == 2
        assert _vec_rows(full) == 2
    finally:
        full.dispose()


def test_a_vector_of_another_model_never_enters_the_index(tmp_path: Path) -> None:
    class Other(FakeEmbedder):
        model = "another-embedder"

    path = tmp_path / "tnl.db"
    full = Database(path)
    try:
        if not full.vec_available:
            pytest.skip("sqlite-vec does not load on this machine")
        upgrade(full)
        _add_items(full, _add_source(full, "tech", "technology"), 3)
        assert embed_missing(full, Other(), now=NOW).embedded == 3
        assert len(_vectors(full)) == 3
        assert _vec_rows(full) == 0
        assert rebuild_vec_index(full) == 0  # the rebuild adds the default model's rows only
        assert _vec_rows(full) == 0
        assert _run(full, FakeEmbedder()).embedded == 3
        assert _vec_rows(full) == 3
    finally:
        full.dispose()


# --- the queue job -------------------------------------------------------------------------


def _job() -> Job:
    return Job(id=1, kind="embed.missing", payload={}, attempts=0, max_attempts=5, lease_owner="t")


async def _call(db: Database, embedder: Any) -> None:
    handler = make_handlers(db, embedder)["embed.missing"]
    await handler(_job(), None)  # type: ignore[arg-type]


async def test_handler_embeds_in_a_thread_and_reports_progress(db: Database) -> None:
    from tnl import events

    _add_items(db, _add_source(db, "tech", "technology"), 3)
    await _call(db, FakeEmbedder())
    assert len(_vectors(db)) == 3
    with db.read() as s:
        seen = [e for e in events.read_since(s, 0) if e.type == "embed.progress"]
        s.expunge_all()
    assert len(seen) == 1
    assert seen[0].data["embedded"] == 3
    assert seen[0].data["failed"] == 0
    assert seen[0].data["remaining"] == 0


async def test_handler_asks_to_run_again_while_items_remain(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tnl.embed as embed_module

    _add_items(db, _add_source(db, "tech", "technology"), 5)
    original = embed_module.embed_missing
    monkeypatch.setattr(
        embed_module, "embed_missing", lambda *a, **k: original(*a, **{**k, "limit": 2})
    )
    with pytest.raises(RetryLater) as raised:
        await _call(db, FakeEmbedder())
    assert raised.value.delay_s == 0
    assert len(_vectors(db)) == 2


async def test_bad_items_alone_do_not_fail_the_job_or_loop_it(db: Database) -> None:
    _add_items(db, _add_source(db, "tech", "technology"), 3)
    await _call(db, FakeEmbedder(fail_on=["item "]))  # every item fails, the probe does not
    assert not _vectors(db)
    assert len(_traces(db, "failed")) == 3


async def test_broken_model_fails_the_job_and_marks_nothing(db: Database) -> None:
    _add_items(db, _add_source(db, "tech", "technology"), 3)
    with pytest.raises(RuntimeError, match="probe"):
        await _call(db, FakeEmbedder(fail_on=[PROBE_TEXT]))
    assert not _vectors(db)
    assert not _traces(db)
    with db.read() as s:
        assert s.scalar(select(func.count()).select_from(EmbedFailure)) == 0


class BlockingEmbedder(FakeEmbedder):
    """Holds the first batch of items until ``release`` is set; ``entered`` says it began."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        if texts != [PROBE_TEXT] and not self.entered.is_set():
            self.entered.set()
            self.release.wait(timeout=10)
        return super().embed_passages(texts)


async def test_a_cancelled_handler_stops_its_thread_after_the_active_batch(db: Database) -> None:
    # Final review finding 17: cancelling the handler returned the lease while the thread
    # went on embedding the whole backlog.
    _add_items(db, _add_source(db, "tech", "technology"), 200)  # batches of 64: four of them
    embedder = BlockingEmbedder()
    task = asyncio.create_task(_call(db, embedder))
    await asyncio.to_thread(embedder.entered.wait, 10)
    task.cancel()
    await asyncio.sleep(0.05)
    embedder.release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    batches = len(embedder.batches)
    assert batches == 2  # the probe and the batch that was running: none after the cancel
    await asyncio.sleep(0.3)
    assert len(embedder.batches) == batches  # the thread has ended
    assert len(_vectors(db)) == 64  # the active batch was stored whole


def test_embed_schedule_is_part_of_all_schedules(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    runtime = build_runtime(settings)
    try:
        with runtime.db.read() as s:
            specs = {spec.key: spec for spec in all_schedules(runtime, s)}
        spec = specs["embed.missing"]
        assert (spec.job_kind, spec.interval_s) == ("embed.missing", 600)
        assert "embed.missing" in runtime.handlers
        assert runtime.embedder.model == EMBED_MODEL
    finally:
        runtime.db.dispose()


@dataclass
class _Quiet:
    """A connector that yields one page of fixed records."""

    count: int
    name: str = "fake"
    snapshot: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list)

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        return RawRecord(
            external_id=str(raw["n"]), kind="note", url=f"https://example.org/{raw['n']}", title="t"
        )

    async def pages(self, **_: Any) -> AsyncIterator[Page]:
        yield Page(
            records=[
                RawRecord(
                    external_id=f"e-{n}",
                    kind="note",
                    url=f"https://example.org/e/{n}",
                    title=f"Title {n}",
                    raw={"n": n},
                )
                for n in range(self.count)
            ],
            cursor={"done": True},
        )


async def test_run_with_new_items_enqueues_one_embed_job(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(CONNECTORS, "fake", _Quiet(2))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    _add_source(db, "tech", "technology")
    fetcher = Fetcher(transport=httpx.MockTransport(lambda request: httpx.Response(599)))
    try:
        run = await intake.run_source(db, fetcher, settings, "tech", clock=lambda: NOW)
        assert run.items_new == 2
        await intake.run_source(db, fetcher, settings, "tech", clock=lambda: NOW)  # nothing new
    finally:
        await fetcher.aclose()
    with db.read() as s:
        jobs = list(s.scalars(select(WorkJob).where(WorkJob.kind == "embed.missing")))
        s.expunge_all()
    assert len(jobs) == 1
    assert jobs[0].dedupe_key == "schedule:embed.missing"
    assert jobs[0].state == "queued"


async def test_run_without_new_items_enqueues_no_embed_job(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(CONNECTORS, "fake", _Quiet(0))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    _add_source(db, "tech", "technology")
    fetcher = Fetcher(transport=httpx.MockTransport(lambda request: httpx.Response(599)))
    try:
        await intake.run_source(db, fetcher, settings, "tech", clock=lambda: NOW)
    finally:
        await fetcher.aclose()
    with db.read() as s:
        assert s.scalar(select(func.count()).select_from(WorkJob)) == 0


async def test_an_active_embed_job_is_not_doubled(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(CONNECTORS, "fake", _Quiet(2))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    _add_source(db, "tech", "technology")
    with db.write() as s:
        enqueue(s, "embed.missing", {}, now=NOW, dedupe_key="schedule:embed.missing")
    fetcher = Fetcher(transport=httpx.MockTransport(lambda request: httpx.Response(599)))
    try:
        await intake.run_source(db, fetcher, settings, "tech", clock=lambda: NOW)
    finally:
        await fetcher.aclose()
    with db.read() as s:
        assert s.scalar(select(func.count()).select_from(WorkJob)) == 1


# --- the module's own names -----------------------------------------------------------------


def test_smoke_still_exports_model_cache_dir() -> None:
    import tnl.embed
    import tnl.smoke
    from tnl.smoke import EMBED_MODEL as smoke_model
    from tnl.smoke import model_cache_dir as smoke_cache_dir

    assert smoke_cache_dir is model_cache_dir is tnl.embed.model_cache_dir
    assert tnl.smoke.EMBED_DIM == EMBED_DIM
    assert smoke_model == EMBED_MODEL == "BAAI/bge-small-en-v1.5"


def test_model_cache_dir_honours_the_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TNL_MODEL_CACHE", str(tmp_path))
    assert model_cache_dir() == tmp_path
    monkeypatch.delenv("TNL_MODEL_CACHE")
    assert model_cache_dir() == Path.home() / ".cache" / "tnl" / "fastembed"


# --- the real model -------------------------------------------------------------------------


def _model_is_cached() -> bool:
    root = model_cache_dir() / "models--Qdrant--bge-small-en-v1.5-onnx-Q" / "snapshots"
    return root.is_dir() and any(root.glob("*/model_optimized.onnx"))


@pytest.fixture(scope="module")
def real_embedder() -> Iterator[FastEmbedEmbedder]:
    if not _model_is_cached():
        pytest.skip(
            f"the embedding model is not in {model_cache_dir()}: fetch it once with "
            "`uv run tnl smoke` (it downloads about 35 MB on the first run)"
        )
    previous = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        yield FastEmbedEmbedder()
    finally:
        if previous is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = previous


def test_real_model_gives_384_dimensions(real_embedder: FastEmbedEmbedder) -> None:
    assert (real_embedder.model, real_embedder.dim) == (EMBED_MODEL, 384)
    assert real_embedder.revision.startswith("fastembed-")
    texts = [
        "Keyword spotting on a Cortex-M4 at 40 microwatts average power",
        "Recipe for slow-cooked tomato pasta sauce",
    ]
    vectors = real_embedder.embed_passages(texts)
    assert vectors.shape == (2, 384)
    assert vectors.dtype == np.float32
    assert np.linalg.norm(vectors, axis=1) == pytest.approx([1.0, 1.0], abs=1e-4)
    query = real_embedder.embed_query("low power embedded keyword detection")
    assert query.shape == (384,)
    scores = vectors @ query
    assert scores[0] > scores[1]


def test_real_model_runs_the_whole_job(db: Database, real_embedder: FastEmbedEmbedder) -> None:
    ids = _add_items(db, _add_source(db, "tech", "technology"), 3)
    stats = embed_missing(db, real_embedder, now=NOW)
    assert stats == EmbedStats(embedded=3, failed=0, remaining=0)
    with db.read() as s:
        assert s.scalar(select(func.count()).select_from(Embedding)) == 3
        assert s.scalar(select(Embedding.model).where(Embedding.item_id == ids[0])) == EMBED_MODEL
