"""Hybrid search: FTS5 keyword ranking and vector ranking, fused with reciprocal rank fusion.

Both channels rank up to ``CANDIDATES`` items; ``rrf`` adds ``1 / (k + rank)`` per channel, so
an item both channels like beats one that only one of them loves, and neither score scale
matters. Search degrades instead of failing: without an embedder, or when it raises, the
result is keyword-only and says so in ``note``.

Known limit: the vector channel is exact (``item_vec``, or a NumPy scan without sqlite-vec),
which is fine for the first year of data (see ``tnl.embed``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from sqlalchemy import bindparam
from sqlalchemy import text as sql
from sqlalchemy.orm import Session

from tnl.db import Database
from tnl.embed import EMBED_MODEL, EMBED_ROLES, Embedder, missing_count

log = logging.getLogger(__name__)

RRF_K = 60
CANDIDATES = 200
# Title counts four times as much as the abstract and the later-version text.
BM25_WEIGHTS = (4.0, 1.0, 1.0)
_TOKEN = re.compile(r"[^\W_]+")
_ERROR_CHARS = 200


@dataclass(frozen=True)
class SearchHit:
    item_id: int
    score: float
    keyword_rank: int | None  # 1-based place in the keyword channel, None if absent from it
    vector_rank: int | None


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    vector_used: bool
    note: str | None


def fts_query(text: str) -> str | None:
    """The runs of letters and digits of ``text``, each in double quotes, joined with ``OR``.

    No character of the user's text reaches FTS5 outside a quoted token, so no input is
    syntax. ``None`` when there is no token.
    """
    tokens = _TOKEN.findall(text)
    if not tokens:
        return None
    return " OR ".join(f'"{token}"' for token in tokens)


def keyword_search(
    s: Session, text: str, *, limit: int = CANDIDATES, roles: Sequence[str] | None = None
) -> list[int]:
    """Item ids, best bm25 first (ties on the lower id). Column 3 is ``latest_text``, so a
    term that only a later version holds still finds the item."""
    query = fts_query(text)
    if query is None or limit <= 0:
        return []
    weights = ", ".join(str(w) for w in BM25_WEIGHTS)
    role_clause = "AND sources.role IN :roles" if roles is not None else ""
    stmt = sql(
        "SELECT items_fts.rowid FROM items_fts "
        "JOIN items ON items.id = items_fts.rowid "
        "JOIN sources ON sources.id = items.source_id "
        f"WHERE items_fts MATCH :q {role_clause} "
        f"ORDER BY bm25(items_fts, {weights}), items_fts.rowid LIMIT :n"
    )
    params: dict[str, object] = {"q": query, "n": limit}
    if roles is not None:
        stmt = stmt.bindparams(bindparam("roles", expanding=True))
        params["roles"] = list(roles)
    return [int(row) for row in s.scalars(stmt, params)]


def _has_vec_table(s: Session) -> bool:
    found = s.scalar(sql("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'item_vec'"))
    return found is not None


def vector_search(
    db: Database,
    s: Session,
    query: np.ndarray,
    *,
    limit: int = CANDIDATES,
    roles: Sequence[str] | None = None,
    model: str = EMBED_MODEL,
) -> list[int]:
    """Item ids, nearest (cosine) first, among the vectors of ``model``.

    ``item_vec`` indexes ``EMBED_MODEL`` only, so it is used when ``model`` is that one,
    sqlite-vec is loaded and the table exists; any other case scans ``embeddings`` with NumPy."""
    if limit <= 0:
        return []
    vector = np.asarray(query, dtype=np.float32).reshape(-1)
    if model == EMBED_MODEL and db.vec_available and _has_vec_table(s):
        return _vec_index_search(s, vector, limit, roles)
    return _scan_search(s, vector, limit, roles, model)


def _vec_index_search(
    s: Session, vector: np.ndarray, limit: int, roles: Sequence[str] | None
) -> list[int]:
    blob = vector.tobytes()
    if roles is None:
        stmt = sql(
            "SELECT item_id FROM item_vec WHERE embedding MATCH :v AND k = :k ORDER BY distance"
        )
        return [int(i) for i in s.scalars(stmt, {"v": blob, "k": limit})]
    stmt = sql(
        "WITH n AS MATERIALIZED "
        "(SELECT item_id, distance FROM item_vec WHERE embedding MATCH :v AND k = :k) "
        "SELECT n.item_id FROM n "
        "JOIN items ON items.id = n.item_id "
        "JOIN sources ON sources.id = items.source_id "
        "WHERE sources.role IN :roles ORDER BY n.distance, n.item_id"
    ).bindparams(bindparam("roles", expanding=True))
    total = int(s.scalar(sql("SELECT count(*) FROM item_vec")) or 0)
    k = limit
    while True:
        found = [int(i) for i in s.scalars(stmt, {"v": blob, "k": k, "roles": list(roles)})]
        if len(found) >= limit or k >= total:
            return found[:limit]
        k *= 2  # not enough eligible neighbours yet: ask for twice as many


def _scan_search(
    s: Session, vector: np.ndarray, limit: int, roles: Sequence[str] | None, model: str
) -> list[int]:
    stmt_text = (
        "SELECT embeddings.item_id, embeddings.vector FROM embeddings "
        "JOIN items ON items.id = embeddings.item_id "
    )
    where = "WHERE embeddings.model = :model AND embeddings.dim = :dim"
    params: dict[str, object] = {"model": model, "dim": vector.shape[0]}
    if roles is not None:
        stmt_text += "JOIN sources ON sources.id = items.source_id "
        where += " AND sources.role IN :roles"
        params["roles"] = list(roles)
    stmt = sql(f"{stmt_text}{where} ORDER BY embeddings.item_id")
    if roles is not None:
        stmt = stmt.bindparams(bindparam("roles", expanding=True))
    ids: list[int] = []
    blobs: list[bytes] = []
    for item_id, blob in s.execute(stmt, params):  # one row per item: (item_id, model) is unique
        ids.append(int(item_id))
        blobs.append(bytes(blob))
    if not ids:
        return []
    matrix = np.frombuffer(b"".join(blobs), dtype=np.float32).reshape(len(ids), -1)
    norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(vector) or 1.0)
    scores = (matrix @ vector) / np.where(norms == 0, 1.0, norms)
    order = np.argsort(-scores, kind="stable")  # ids are ascending, so ties keep the lower id
    return [ids[i] for i in order[:limit]]


def rrf(rankings: Sequence[Sequence[int]], *, k: int = RRF_K) -> list[tuple[int, float]]:
    """``(item_id, score)``, best first. Score is the sum over rankings of ``1 / (k + rank)``,
    rank from 1; ties break on the lower item id."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:_ERROR_CHARS]


def _query_vector(embedder: Embedder, text: str) -> np.ndarray:
    vector = np.asarray(embedder.embed_query(text), dtype=np.float32)
    if vector.shape != (embedder.dim,):
        raise ValueError(f"the embedder returned shape {vector.shape}, expected {(embedder.dim,)}")
    if not np.isfinite(vector).all():
        raise ValueError("the embedder returned a vector with NaN or infinite values")
    return vector


def search(
    db: Database,
    embedder: Embedder | None,
    text: str,
    *,
    limit: int = 50,
    roles: Sequence[str] | None = EMBED_ROLES,
) -> SearchResult:
    """Keyword and vector rankings fused with RRF; never raises for bad input.

    ``note`` says why the vector channel is missing, and how many items still lack a vector
    (they can only be found by keywords), so a search over a partial index does not look
    complete.
    """
    notes: list[str] = []
    vector_used = False
    keyword: list[int] = []
    nearest: list[int] = []
    model = embedder.model if embedder is not None else EMBED_MODEL
    with db.read() as s:
        keyword = keyword_search(s, text, roles=roles)
        if embedder is None:
            notes.append("no embedder: keyword results only")
        elif not text.strip():
            notes.append("empty query: keyword results only")
        else:
            try:
                query = _query_vector(embedder, text)
                nearest = vector_search(db, s, query, roles=roles, model=embedder.model)
                vector_used = True
            except Exception as exc:
                log.warning("vector search failed, keyword results only: %s", _describe(exc))
                notes.append(f"vector search failed ({_describe(exc)}): keyword results only")
        missing = missing_count(s, model)
    if missing:
        notes.append(f"{missing} items have no vector yet and can only be found by keywords")
    fused = rrf([keyword, nearest])
    by_keyword = {item_id: rank for rank, item_id in enumerate(keyword, start=1)}
    by_vector = {item_id: rank for rank, item_id in enumerate(nearest, start=1)}
    hits = [
        SearchHit(item_id, score, by_keyword.get(item_id), by_vector.get(item_id))
        for item_id, score in fused[: max(limit, 0)]
    ]
    return SearchResult(hits=hits, vector_used=vector_used, note="; ".join(notes) or None)


__all__ = [
    "BM25_WEIGHTS",
    "CANDIDATES",
    "RRF_K",
    "SearchHit",
    "SearchResult",
    "fts_query",
    "keyword_search",
    "rrf",
    "search",
    "vector_search",
]
