"""Hybrid search: the FTS5 query, the two channels, the fusion and what degrades."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import text, update

from tests.conftest import NOW
from tests.test_embed import FakeEmbedder
from tnl.db import Database
from tnl.db.migrate import upgrade
from tnl.db.models import Embedding, Item, Source
from tnl.embed import EMBED_DIM, EMBED_MODEL, embed_missing
from tnl.search import (
    SearchResult,
    fts_query,
    keyword_search,
    rrf,
    search,
    vector_search,
)

# ``item_vec`` indexes ``EMBED_MODEL`` only; the fixed embedder uses it so the index is exercised.
MODEL = EMBED_MODEL
OTHER = "another-embedder"


class FixedEmbedder:
    """Answers every query with ``query`` (default: the first axis); can be made to raise."""

    model = MODEL
    revision = "fixed-1"
    dim = EMBED_DIM

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def embed_passages(self, texts: object) -> np.ndarray:
        raise AssertionError("search never embeds passages")

    def embed_query(self, text: str) -> np.ndarray:
        if self.fail:
            raise RuntimeError("the model fell over")
        return _axis(0.0)


def _axis(angle: float) -> np.ndarray:
    """A unit vector at ``angle`` radians from the first axis, in the plane of the first two."""
    vector = np.zeros(EMBED_DIM, dtype=np.float32)
    vector[0] = np.cos(angle)
    vector[1] = np.sin(angle)
    return vector


def _source(db: Database, key: str, role: str) -> int:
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


def _item(db: Database, source_id: int, title: str, body: str = "nothing of note") -> int:
    with db.write() as s:
        row = Item(
            source_id=source_id,
            kind="note",
            url=f"https://example.org/{title}",
            title=title,
            body=body,
            latest_text=None,
            authors=[],
            published_at=None,
            first_seen_at=NOW,
            content_hash=f"h-{title}",
        )
        s.add(row)
        s.flush()
        return row.id


def _vector(db: Database, item_id: int, vector: np.ndarray, *, model: str = MODEL) -> None:
    """Store a vector as ``embed`` does: in ``embeddings`` and, where it loads, ``item_vec``."""
    data = vector.astype(np.float32).tobytes()
    with db.write() as s:
        s.add(
            Embedding(
                item_id=item_id,
                model=model,
                revision="x",
                dim=EMBED_DIM,
                vector=data,
                text_hash="h",
                created_at=NOW,
            )
        )
        if db.vec_available and model == EMBED_MODEL:
            s.execute(
                text("INSERT INTO item_vec(item_id, embedding) VALUES (:i, :v)"),
                {"i": item_id, "v": data},
            )


@pytest.fixture
def tech(db: Database) -> int:
    return _source(db, "tech", "technology")


# --- fts_query --------------------------------------------------------------------------


def test_fts_query_quotes_every_token() -> None:
    assert fts_query("C++ AND (NOT -low-power:*") == '"C" OR "AND" OR "NOT" OR "low" OR "power"'


def test_fts_query_of_punctuation_is_none() -> None:
    assert fts_query("  ()*:- ") is None


def test_keyword_search_of_punctuation_finds_nothing(db: Database, tech: int) -> None:
    _item(db, tech, "anything")
    with db.read() as s:
        assert keyword_search(s, "  ()*:- ") == []


@pytest.mark.parametrize(
    "text_", ['"', "a:b", "NEAR(", "-x", "x*", "3.2×", "naïve Bayes", "x" * 5000, ""]
)
def test_search_never_raises_on_odd_input(db: Database, tech: int, text_: str) -> None:
    _item(db, tech, "naive bayes", "a:b and x")
    result = search(db, None, text_)
    assert isinstance(result, SearchResult)
    assert isinstance(result.hits, list)


def test_search_never_raises_on_odd_input_with_an_embedder(db: Database, tech: int) -> None:
    _item(db, tech, "naive bayes")
    for odd in ['"', "NEAR(", "x" * 5000, ""]:
        result = search(db, FixedEmbedder(), odd)
        assert isinstance(result, SearchResult)
        assert isinstance(result.hits, list)


# --- rrf --------------------------------------------------------------------------------


def test_rrf_scores() -> None:
    assert rrf([[1, 2], [2, 3]])[0] == (2, pytest.approx(1 / 62 + 1 / 61))


def test_rrf_orders_by_score_then_lower_id() -> None:
    fused = rrf([[9, 4], [4, 9], [7]])
    assert [item for item, _ in fused] == [4, 9, 7]  # 4 and 9 tie; the lower id first
    assert rrf([[5], [3]]) == [(3, pytest.approx(1 / 61)), (5, pytest.approx(1 / 61))]
    assert rrf([]) == []
    assert rrf([[], []]) == []


def test_rrf_k_is_a_parameter() -> None:
    assert rrf([[1]], k=10) == [(1, pytest.approx(1 / 11))]


# --- the channels together ---------------------------------------------------------------


def test_hit_carries_its_rank_in_each_channel(db: Database, tech: int) -> None:
    in_title = _item(db, tech, "zebra", "grass and water")
    in_body = _item(db, tech, "plain", "a zebra in the grass")
    neither = _item(db, tech, "other", "sky and cloud")
    _vector(db, neither, _axis(0.0))
    _vector(db, in_body, _axis(0.5))
    _vector(db, in_title, _axis(1.0))

    result = search(db, FixedEmbedder(), "zebra")

    assert result.vector_used is True
    by_id = {hit.item_id: hit for hit in result.hits}
    assert (by_id[in_title].keyword_rank, by_id[in_title].vector_rank) == (1, 3)
    assert (by_id[in_body].keyword_rank, by_id[in_body].vector_rank) == (2, 2)
    assert (by_id[neither].keyword_rank, by_id[neither].vector_rank) == (None, 1)
    assert by_id[in_body].score == pytest.approx(1 / 62 + 1 / 62)
    assert by_id[in_title].score == pytest.approx(1 / 61 + 1 / 63)
    assert [hit.item_id for hit in result.hits] == [in_title, in_body, neither]
    assert result.note is None


def test_search_without_embedder_is_keyword_only_and_says_so(db: Database, tech: int) -> None:
    found = _item(db, tech, "zebra")
    result = search(db, None, "zebra")
    assert result.vector_used is False
    assert result.note is not None
    assert "embedder" in result.note
    assert [hit.item_id for hit in result.hits] == [found]
    assert result.hits[0].vector_rank is None


def test_embedder_that_raises_degrades_instead_of_failing(db: Database, tech: int) -> None:
    found = _item(db, tech, "zebra")
    _vector(db, found, _axis(0.0))
    result = search(db, FixedEmbedder(fail=True), "zebra")
    assert result.vector_used is False
    assert result.note is not None
    assert "the model fell over" in result.note
    assert [hit.item_id for hit in result.hits] == [found]


def test_embedder_with_the_wrong_shape_degrades(db: Database, tech: int) -> None:
    class Short(FixedEmbedder):
        def embed_query(self, text: str) -> np.ndarray:
            return np.ones(3, dtype=np.float32)

    found = _item(db, tech, "zebra")
    result = search(db, Short(), "zebra")
    assert result.vector_used is False
    assert result.note is not None and "shape" in result.note
    assert [hit.item_id for hit in result.hits] == [found]


def test_note_counts_items_without_a_vector(db: Database, tech: int) -> None:
    done = _item(db, tech, "zebra one")
    _item(db, tech, "zebra two")
    _item(db, tech, "zebra three")
    _vector(db, done, _axis(0.0))
    partial = search(db, FixedEmbedder(), "zebra")
    assert partial.vector_used is True
    assert partial.note is not None and "2 items" in partial.note
    assert {hit.item_id for hit in partial.hits} >= {done}
    assert len(partial.hits) == 3  # the two without a vector are found by their words

    with db.write() as s:
        rest = [i for (i,) in s.execute(text("SELECT id FROM items WHERE id <> :d"), {"d": done})]
    for item_id in rest:
        _vector(db, item_id, _axis(1.0))
    assert search(db, FixedEmbedder(), "zebra").note is None


def test_limit_cuts_the_fused_list(db: Database, tech: int) -> None:
    for n in range(5):
        _item(db, tech, f"zebra {n}")
    assert len(search(db, None, "zebra", limit=3).hits) == 3
    assert search(db, None, "zebra", limit=0).hits == []


# --- the vector channel -----------------------------------------------------------------


def test_numpy_fallback_matches_sqlite_vec(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    full = Database(path)
    try:
        if not full.vec_available:
            pytest.skip("sqlite-vec does not load on this machine")
        upgrade(full)
        source = _source(full, "tech", "technology")
        for n in range(40):
            _item(full, source, f"item {n:02d}", f"body {n}")
        embed_missing(full, FakeEmbedder(), now=NOW)
        query = FakeEmbedder().embed_query("item 07")
        with full.read() as s:
            with_index = vector_search(full, s, query, limit=10)
    finally:
        full.dispose()
    plain = Database(path, load_vec=False)
    try:
        assert plain.vec_available is False
        with plain.read() as s:
            scanned = vector_search(plain, s, query, limit=10)
    finally:
        plain.dispose()
    assert len(with_index) == 10
    assert scanned == with_index


def test_vector_search_scans_when_the_index_table_is_missing(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    plain = Database(path, load_vec=False)
    try:
        upgrade(plain)
    finally:
        plain.dispose()
    full = Database(path)
    try:
        source = _source(full, "tech", "technology")
        near = _item(full, source, "near")
        far = _item(full, source, "far")
        with full.write() as s:
            for item_id, angle in ((near, 0.1), (far, 1.0)):
                s.add(
                    Embedding(
                        item_id=item_id,
                        model=MODEL,
                        revision="x",
                        dim=EMBED_DIM,
                        vector=_axis(angle).tobytes(),
                        text_hash="h",
                        created_at=NOW,
                    )
                )
        with full.read() as s:
            assert vector_search(full, s, _axis(0.0)) == [near, far]
    finally:
        full.dispose()


def test_role_filter_excludes_attention_items(db: Database, tech: int) -> None:
    attention = _source(db, "hn", "attention")
    wanted = _item(db, tech, "zebra paper")
    loud = _item(db, attention, "zebra thread")
    _vector(db, wanted, _axis(1.0))
    _vector(db, loud, _axis(0.0))  # nearest of all

    default = search(db, FixedEmbedder(), "zebra")
    assert [hit.item_id for hit in default.hits] == [wanted]

    everything = search(db, FixedEmbedder(), "zebra", roles=None)
    assert {hit.item_id for hit in everything.hits} == {wanted, loud}

    with db.read() as s:
        assert keyword_search(s, "zebra", roles=("attention",)) == [loud]
        assert vector_search(db, s, _axis(0.0), roles=("technology", "problem")) == [wanted]
        assert vector_search(db, s, _axis(0.0), limit=1, roles=None) == [loud]


def test_role_filter_still_finds_an_eligible_neighbour_far_down_the_list(
    db: Database, tech: int
) -> None:
    attention = _source(db, "hn", "attention")
    for n in range(40):
        _vector(db, _item(db, attention, f"thread {n}"), _axis(0.01 * n))
    wanted = _item(db, tech, "the paper")
    _vector(db, wanted, _axis(1.5))  # farther than all forty
    with db.read() as s:
        assert vector_search(db, s, _axis(0.0), limit=1, roles=("technology",)) == [wanted]
        assert vector_search(db, s, _axis(0.0), limit=5, roles=("technology",)) == [wanted]


def test_role_filter_far_down_the_list_without_the_index(tmp_path: Path) -> None:
    plain = Database(tmp_path / "tnl.db", load_vec=False)
    try:
        upgrade(plain)
        hn = _source(plain, "hn", "attention")
        paper_source = _source(plain, "tech", "technology")
        for n in range(20):
            _vector(plain, _item(plain, hn, f"thread {n}"), _axis(0.01 * n))
        wanted = _item(plain, paper_source, "the paper")
        _vector(plain, wanted, _axis(1.5))
        with plain.read() as s:
            assert vector_search(plain, s, _axis(0.0), limit=1, roles=("technology",)) == [wanted]
    finally:
        plain.dispose()


# --- the keyword channel ----------------------------------------------------------------


def test_title_outweighs_body(db: Database, tech: int) -> None:
    in_body = _item(db, tech, "plain", "a quokka in the grass")
    in_title = _item(db, tech, "quokka", "grass and water")
    with db.read() as s:
        assert keyword_search(s, "quokka") == [in_title, in_body]


def test_term_only_in_a_later_version_finds_the_item(db: Database, tech: int) -> None:
    item_id = _item(db, tech, "plain title", "plain body")
    with db.read() as s:
        assert keyword_search(s, "quokka") == []
    with db.write() as s:
        s.execute(
            update(Item).where(Item.id == item_id).values(latest_text="plain title\nquokka body")
        )
    with db.read() as s:
        assert keyword_search(s, "quokka") == [item_id]
    assert [hit.item_id for hit in search(db, None, "quokka").hits] == [item_id]


def test_the_missing_count_without_an_embedder_is_that_of_the_default_model(
    db: Database, tech: int
) -> None:
    """Without an embedder the missing count is that of the default model."""
    _item(db, tech, "zebra")
    result = search(db, None, "zebra")
    assert result.note is not None and "1 items have no vector yet" in result.note


# --- one model at a time ----------------------------------------------------------------


@pytest.mark.parametrize("with_index", [True, False])
def test_a_second_models_vectors_are_never_ranked_for_the_first(
    tmp_path: Path, with_index: bool
) -> None:
    database = Database(tmp_path / "tnl.db", load_vec=with_index)
    try:
        if with_index and not database.vec_available:
            pytest.skip("sqlite-vec does not load on this machine")
        upgrade(database)
        source = _source(database, "tech", "technology")
        ours = _item(database, source, "ours")
        theirs = _item(database, source, "theirs")
        also = _item(database, source, "also theirs")
        _vector(database, ours, _axis(1.0))  # far from the query, but of the right model
        _vector(database, theirs, _axis(0.0), model=OTHER)  # on the query, of another model
        _vector(database, also, _axis(0.1), model=OTHER)
        _vector(database, theirs, _axis(0.0), model=MODEL)  # theirs has a vector of ours too
        with database.read() as s:
            assert vector_search(database, s, _axis(0.0), model=MODEL) == [theirs, ours]
            assert vector_search(database, s, _axis(0.0), model=OTHER) == [theirs, also]
            assert vector_search(database, s, _axis(0.0), model="never-embedded") == []
        result = search(database, FixedEmbedder(), "x")
        assert [hit.item_id for hit in result.hits if hit.vector_rank] == [theirs, ours]
        assert result.note is not None and "1 items have no vector yet" in result.note
    finally:
        database.dispose()
