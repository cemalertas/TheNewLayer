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

## Open issue for step 1: SQLite version

The project's interpreter (uv-managed CPython 3.13.5) links **SQLite 3.49.1**. The research report for this design said a WAL-reset corruption bug was fixed in 3.51.3, with backports in 3.44.6 and 3.50.7. That claim came from a research helper and has not been checked against sqlite.org by me.

- 3.49.1 is older than every fixed version named there.
- The system Python on this PC (3.13.14) links SQLite 3.50.4, which is also not one of the fixed versions.

Step 1 must: read the SQLite advisory directly, decide whether the bug can occur in a single-process, one-writer setup, and if it can, pin an interpreter whose SQLite carries the fix before any real data is stored.

## Other notes

- FastEmbed's default model cache is the Windows temp folder, which is wiped by routine cleanup. `tnl` now keeps models in `~/.cache/tnl/fastembed` (override with `TNL_MODEL_CACHE`).
- The Hugging Face cache cannot use symlinks on this machine without Developer Mode. It still works; it only uses more disk.
