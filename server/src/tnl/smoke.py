"""Smoke test of the storage foundations on this machine.

Checks SQLite (WAL, FTS5), the sqlite-vec extension with a NumPy fallback, and
local embeddings. Every check reports its failure instead of raising, so one
missing piece does not hide the state of the others.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from tnl import cli
from tnl.sqlite_guard import has_wal_reset_fix

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
EMBED_DIM = 384

_SAMPLE_TEXTS = [
    "Keyword spotting on a Cortex-M4 at 40 microwatts average power",
    "A 3.2x reduction in inference memory for transformer models",
    "Low-cost mmWave radar module for occupancy sensing",
    "Recipe for slow-cooked tomato pasta sauce",
]


@dataclass(frozen=True)
class SmokeReport:
    python: str
    sqlite_version: str
    wal: bool
    wal_reset_fix: bool  # False: this SQLite can corrupt a WAL database (see sqlite_guard)
    fts5: bool
    vec_loaded: bool
    vec_version: str | None
    vec_knn_ok: bool
    numpy_knn_ok: bool
    embed_model: str
    embed_dim: int | None
    embed_ms_per_text: float | None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            self.wal
            and self.wal_reset_fix
            and self.fts5
            and self.embed_dim == EMBED_DIM
            and (self.vec_knn_ok or self.numpy_knn_ok)
        )


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _load_vec(conn: sqlite3.Connection) -> str:
    """Load sqlite-vec into this connection and return its version."""
    import sqlite_vec

    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)
    row = conn.execute("SELECT vec_version()").fetchone()
    return str(row[0])


def fts_probe(db_path: Path, docs: list[tuple[str, str]], query: str) -> list[str]:
    """Index ``(id, text)`` docs in FTS5 and return matching ids, best first."""
    conn = _connect(db_path)
    try:
        conn.execute("DROP TABLE IF EXISTS fts_probe")  # a rerun starts from nothing
        conn.execute("CREATE VIRTUAL TABLE fts_probe USING fts5(doc_id UNINDEXED, body)")
        conn.executemany("INSERT INTO fts_probe(doc_id, body) VALUES (?, ?)", docs)
        conn.commit()
        rows = conn.execute(
            "SELECT doc_id FROM fts_probe WHERE fts_probe MATCH ? ORDER BY bm25(fts_probe)",
            (query,),
        ).fetchall()
        return [str(r[0]) for r in rows]
    finally:
        conn.close()


def _numpy_knn(vectors: dict[str, list[float]], query: list[float], k: int) -> list[str]:
    ids = list(vectors)
    matrix = np.asarray([vectors[i] for i in ids], dtype=np.float32)
    q = np.asarray(query, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(q)
    scores = (matrix @ q) / np.where(norms == 0, 1.0, norms)
    order = np.argsort(-scores)[:k]
    return [ids[int(i)] for i in order]


def _vec_knn(
    conn: sqlite3.Connection, vectors: dict[str, list[float]], query: list[float], k: int
) -> list[str]:
    import sqlite_vec

    ids = list(vectors)
    dim = len(query)
    conn.execute("DROP TABLE IF EXISTS vec_probe")  # a rerun starts from nothing
    conn.execute(f"CREATE VIRTUAL TABLE vec_probe USING vec0(embedding float[{dim}])")
    conn.executemany(
        "INSERT INTO vec_probe(rowid, embedding) VALUES (?, ?)",
        [(n, sqlite_vec.serialize_float32(vectors[i])) for n, i in enumerate(ids, start=1)],
    )
    conn.commit()
    rows = conn.execute(
        "SELECT rowid FROM vec_probe WHERE embedding MATCH ? AND k = ? ORDER BY distance",
        (sqlite_vec.serialize_float32(query), k),
    ).fetchall()
    return [ids[int(r[0]) - 1] for r in rows]


def knn_probe(
    db_path: Path, vectors: dict[str, list[float]], query: list[float], k: int
) -> list[str]:
    """Nearest ``k`` ids to ``query``: sqlite-vec when it loads, NumPy otherwise."""
    conn = _connect(db_path)
    try:
        try:
            _load_vec(conn)
        except Exception:
            return _numpy_knn(vectors, query, k)
        return _vec_knn(conn, vectors, query, k)
    finally:
        conn.close()


def model_cache_dir() -> Path:
    """Where embedding models are kept. The library default is the temp folder, which gets wiped."""
    override = os.environ.get("TNL_MODEL_CACHE")
    return Path(override) if override else Path.home() / ".cache" / "tnl" / "fastembed"


def _embed_check() -> tuple[str, int, float]:
    """Embed a few texts locally; return (model, dimension, milliseconds per text)."""
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from fastembed import TextEmbedding

    model = TextEmbedding(EMBED_MODEL, cache_dir=str(model_cache_dir()))
    list(model.embed(_SAMPLE_TEXTS[:1]))  # first call loads the model; keep it out of the timing
    texts = _SAMPLE_TEXTS * 5
    started = time.perf_counter()
    vectors = list(model.embed(texts))
    elapsed_ms = (time.perf_counter() - started) * 1000
    return EMBED_MODEL, len(vectors[0]), elapsed_ms / len(texts)


def run_smoke(db_path: Path) -> SmokeReport:
    errors: list[str] = []

    def attempt[T](label: str, check: Callable[[], T], default: T) -> T:
        try:
            return check()
        except Exception as exc:
            errors.append(f"{label}: {type(exc).__name__}: {exc}")
            return default

    def wal_check() -> bool:
        conn = _connect(db_path)
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            return str(mode).lower() == "wal"
        finally:
            conn.close()

    def fts_check() -> bool:
        hits = fts_probe(
            db_path, [("a", "energy harvesting sensor"), ("b", "cooking pasta")], "sensor"
        )
        return hits[:1] == ["a"]

    probe_vectors = {"x": [1.0, 0.0, 0.0], "y": [0.0, 1.0, 0.0], "z": [0.0, 0.0, 1.0]}
    probe_query = [0.9, 0.1, 0.0]

    def vec_version_check() -> str | None:
        conn = _connect(db_path)
        try:
            return _load_vec(conn)
        finally:
            conn.close()

    def vec_knn_check() -> bool:
        conn = _connect(db_path)
        try:
            _load_vec(conn)
            return _vec_knn(conn, probe_vectors, probe_query, 1) == ["x"]
        finally:
            conn.close()

    wal = attempt("wal", wal_check, False)
    fts5 = attempt("fts5", fts_check, False)
    vec_version = attempt("sqlite-vec load", vec_version_check, None)
    vec_knn_ok = attempt("sqlite-vec knn", vec_knn_check, False) if vec_version else False
    numpy_knn_ok = attempt(
        "numpy knn", lambda: _numpy_knn(probe_vectors, probe_query, 1) == ["x"], False
    )
    embed = attempt("embedding", _embed_check, None)
    if not has_wal_reset_fix(sqlite3.sqlite_version_info):
        errors.append(
            f"sqlite: {sqlite3.sqlite_version} has the WAL-reset corruption bug; "
            "need 3.51.3 or later (or 3.44.6+, 3.50.7+)"
        )

    return SmokeReport(
        python=sys.version.split()[0],
        sqlite_version=sqlite3.sqlite_version,
        wal=wal,
        wal_reset_fix=has_wal_reset_fix(sqlite3.sqlite_version_info),
        fts5=fts5,
        vec_loaded=vec_version is not None,
        vec_version=vec_version,
        vec_knn_ok=vec_knn_ok,
        numpy_knn_ok=numpy_knn_ok,
        embed_model=embed[0] if embed else EMBED_MODEL,
        embed_dim=embed[1] if embed else None,
        embed_ms_per_text=round(embed[2], 2) if embed else None,
        errors=errors,
    )


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", type=Path, default=Path("var") / "smoke.db")


def _handle(namespace: argparse.Namespace) -> int:
    report = run_smoke(namespace.db)
    print(json.dumps({**asdict(report), "ok": report.ok}, indent=2))
    return 0 if report.ok else 1


cli.register("smoke", "check SQLite, vector search and local embeddings", _handle, _configure)
