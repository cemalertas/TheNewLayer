# Step 0 — storage and embedding smoke test

Run on 2026-11-30 with `uv run tnl smoke` on the development PC (Windows 11, Ryzen 7 7800X3D, RTX 5070 Ti).

```json
{
  "python": "3.13.5",
  "sqlite_version": "3.49.1",
  "wal": true,
  "fts5": true,
  "vec_loaded": true,
  "vec_version": "v0.1.9",
  "vec_knn_ok": true,
  "numpy_knn_ok": true,
  "embed_model": "BAAI/bge-small-en-v1.5",
  "embed_dim": 384,
  "embed_ms_per_text": 2.67,
  "errors": [],
  "ok": true
}
```

## What this shows

- WAL mode and FTS5 work in the SQLite linked to the project's Python.
- `sqlite-vec` 0.1.9 loads as an extension on Windows and returns the correct nearest neighbour.
- The NumPy fallback also returns the correct neighbour, so losing the extension would not stop the system.
- Local embeddings work without PyTorch: 384 dimensions, about 2.7 ms per short text on CPU after model load. At that rate 5,000 items take roughly 13 seconds. This was measured on 20 short sentences, not on full abstracts; expect several times longer per abstract.

## Decision

**Vector search = sqlite-vec.** It loaded and answered correctly; the NumPy scan stays as the automatic fallback.

## SQLite version: resolved on 2026-11-30

The run above used CPython 3.13.5, which links **SQLite 3.49.1**. That version has the WAL-reset bug.

Checked by me on https://sqlite.org/wal.html, section 11 ("The WAL-Reset Bug"):

- Present in every version from 3.7.0 to 3.51.2. Fixed in 3.51.3 (2026-03-13) and later. Backports: 3.44.6 and 3.50.7.
- It affects WAL databases with two or more connections on the same file, "in separate threads or processes", when two of them write or checkpoint at the same instant.
- A checkpoint that overlaps a commit can leave part of a transaction out of the database file, which corrupts it.
- SQLite calls it unlikely in common use, and advises upgrading because the consequence is serious. A reproducer that needs no special test hook was published in August 2026.

This application will hold several connections to one WAL database in one process, so the condition applies.

What changed:

- The project is pinned to the uv-managed **CPython 3.13.18** (`server/.python-version`), which links **SQLite 3.53.1**.
- `tnl.sqlite_guard.require_wal_safe()` raises on an affected version. The storage layer in step 1 calls it before opening the database.
- `tnl smoke` now reports `wal_reset_fix` and fails without it. A test fails if the project's interpreter links an affected SQLite.

Second run, same PC, after the change: Python 3.13.18, SQLite 3.53.1, `wal_reset_fix` true, all other checks as above, 1.92 ms per text.

## Other notes

- FastEmbed's default model cache is the Windows temp folder, which is wiped by routine cleanup. `tnl` now keeps models in `~/.cache/tnl/fastembed` (override with `TNL_MODEL_CACHE`).
- The Hugging Face cache cannot use symlinks on this machine without Developer Mode. It still works; it only uses more disk.
