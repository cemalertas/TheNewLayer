"""Five fixed queries over the 266 items of ``bench/screen_v0.json`` with the real model.

The queries, the weights, RRF k = 60 and "within the first 10 hits" are fixed. If one fails,
report it with the ranks in the message; never change the query, a weight, k or the criterion.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.conftest import NOW
from tests.test_embed import _model_is_cached
from tnl.db import Database
from tnl.db.migrate import upgrade
from tnl.db.models import Item, Source
from tnl.embed import FastEmbedEmbedder, embed_missing, model_cache_dir
from tnl.search import SearchHit, SearchResult, search

BENCH = Path(__file__).resolve().parents[1] / "bench" / "screen_v0.json"
TOP = 10


@dataclass(frozen=True)
class Golden:
    query: str
    expected: tuple[str, ...]  # any one of these counts
    max_vector_rank: int | None = None


GOLDEN = [
    Golden("Gaussian Splatting", ("A001",)),
    Golden("wake word detection on a tiny low-power chip", ("A008",), max_vector_rank=3),
    Golden('"1-bit" LLMs: 1.58 bits (ternary weights)', ("A018",)),
    Golden("speech-to-text trained on 680,000 hours of weakly labelled audio", ("A029",)),
    Golden("robot arms teleoperation cheap hardware", ("A013", "A021")),
]


@dataclass
class Corpus:
    db: Database
    embedder: FastEmbedEmbedder
    item_of: dict[str, int]  # bench id -> item id


@pytest.fixture(scope="module")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Corpus]:
    if not _model_is_cached():
        pytest.skip(
            f"the embedding model is not in {model_cache_dir()}: fetch it once with "
            "`uv run tnl smoke` (it downloads about 35 MB on the first run)"
        )
    previous = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    db = Database(tmp_path_factory.mktemp("golden") / "tnl.db")
    try:
        upgrade(db)
        records = json.loads(BENCH.read_text(encoding="utf-8"))
        assert len(records) == 266
        item_of: dict[str, int] = {}
        with db.write() as s:
            source = Source(
                key="bench",
                name="bench",
                role="technology",
                connector="fake",
                config={},
                state="active",
                interval_s=3600,
                created_at=NOW,
                hosts=["example.org"],
            )
            s.add(source)
            s.flush()
            rows = {
                record["id"]: Item(
                    source_id=source.id,
                    kind="paper",
                    url=f"https://example.org/{record['id']}",
                    title=record["title"],
                    body=record["abstract"],
                    latest_text=None,
                    authors=[],
                    published_at=None,
                    first_seen_at=NOW,
                    content_hash=record["id"],
                )
                for record in records
            }
            s.add_all(rows.values())
            s.flush()
            item_of = {bench_id: row.id for bench_id, row in rows.items()}
        embedder = FastEmbedEmbedder()
        stats = embed_missing(db, embedder, now=NOW)
        assert (stats.embedded, stats.failed, stats.remaining) == (266, 0, 0)
        yield Corpus(db, embedder, item_of)
    finally:
        db.dispose()
        if previous is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = previous


def ranks(result: SearchResult, item_id: int) -> tuple[int | None, int | None, int | None]:
    """``(keyword, vector, fused)`` rank of the item; the fused rank counts from 1."""
    for place, hit in enumerate(result.hits, start=1):
        if hit.item_id == item_id:
            return hit.keyword_rank, hit.vector_rank, place
    return None, None, None


def _best(result: SearchResult, ids: list[int]) -> SearchHit | None:
    found = [hit for hit in result.hits if hit.item_id in ids]
    return found[0] if found else None


@pytest.mark.parametrize("golden", GOLDEN, ids=[g.query[:30] for g in GOLDEN])
def test_golden_query(corpus: Corpus, golden: Golden) -> None:
    result = search(corpus.db, corpus.embedder, golden.query)
    assert result.vector_used is True
    assert result.note is None
    ids = [corpus.item_of[name] for name in golden.expected]
    report = {
        name: ranks(result, corpus.item_of[name]) for name in golden.expected
    }  # (keyword, vector, fused)
    hit = _best(result, ids)
    assert hit is not None, f"{golden.query!r}: none of {golden.expected} in the hits {report}"
    fused = [h.item_id for h in result.hits].index(hit.item_id) + 1
    assert fused <= TOP, f"{golden.query!r}: fused rank {fused} > {TOP}; ranks {report}"
    if golden.max_vector_rank is not None:
        assert hit.vector_rank is not None
        assert hit.vector_rank <= golden.max_vector_rank, (
            f"{golden.query!r}: vector rank {hit.vector_rank} > {golden.max_vector_rank}; "
            f"ranks {report}"
        )
