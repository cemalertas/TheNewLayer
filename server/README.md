# tnl — the TheNewLayer v2 server

Design: [`../docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md`](../docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md). Current state: [`../docs/research/step0-summary.md`](../docs/research/step0-summary.md).

## Requirements

| Need | For | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | everything | Installs the pinned Python (`.python-version`, 3.13.18) and the dependencies |
| SQLite 3.51.3 or later | storage | Comes with the pinned Python (3.53.1). Older versions have a WAL corruption bug; `tnl smoke` and a test refuse them |
| [Ollama](https://ollama.com) on `127.0.0.1:11434` | local models | `ollama pull gemma4:12b-it-q4_K_M` and `ollama pull qwen3.5:9b-q4_K_M` |
| `claude`, `codex`, `agy` command-line tools, signed in | optional second opinions | Only used when a command names them. No API keys are used |
| An NVIDIA GPU with `nvidia-smi` | benchmark VRAM readings only | |

## Set up and check

```
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

## Commands

| Command | What it does |
|---|---|
| `uv run tnl` | Starts the server: same as `uv run tnl serve` |
| `uv run tnl serve [--port N] [--no-worker]` | The API, the worker and the scheduler in one process on `127.0.0.1:8600`. Takes the instance lock first; Ctrl+C stops it and gives back every job it held. `--no-worker` serves the API only, so nothing is fetched. The web app is served at `/` once `web/dist` exists; until then `/` says how to build it |
| `uv run tnl openapi --out openapi.json` | Rewrites the API description in `server/openapi.json`. A test fails when the file is out of date |
| `uv run tnl smoke` | Checks SQLite (WAL, FTS5, the WAL-reset fix), `sqlite-vec`, and local embeddings on this machine |
| `uv run tnl probe` | Calls every source endpoint in `src/tnl/data/probe_targets.toml` once and writes a report |
| `uv run tnl e0 --backends ollama,codex,agy,claude` | Screens ten sample items on each AI backend. Subscription tools get one call each |
| `uv run tnl bench-screen --models <name>` | Runs the screening benchmark on a local model |
| `uv run python bench/analyse.py "bench/results/screen_v0/*.json"` | Rebuilds the benchmark tables from the stored runs |
| `uv run tnl label` | Opens the page for labelling recent papers. See [`bench/labels/README.md`](bench/labels/README.md) |

## Folders

| Path | Content |
|---|---|
| `src/tnl/` | The package. `llm/` holds the four AI backend adapters |
| `tests/` | Tests. `tests/llm/fixtures/` holds captured output of the real command-line tools |
| `bench/` | Benchmark datasets, stored runs (`results/`), owner labels (`labels/`), analysis scripts |
| `var/` | Scratch output and local databases. Git-ignored |

## Environment variables

| Variable | Effect |
|---|---|
| `TNL_MODEL_CACHE` | Where the embedding model is cached. Default `~/.cache/tnl/fastembed` |

Variables that would make a command-line tool bill an API account (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and similar) are removed from the environment of every tool this package starts.
