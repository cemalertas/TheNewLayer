# tnl — the TheNewLayer v2 server

Design: [`../docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md`](../docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md). Current state: [`../docs/research/step1-summary.md`](../docs/research/step1-summary.md) (step 1: the spine and intake), after [`../docs/research/step0-summary.md`](../docs/research/step0-summary.md).

## Start

```
cd web && npm install && npm run build && cd ..
cd server && uv run tnl
```

Then open `http://127.0.0.1:8600/`. The server reads every active source on its schedule; Ctrl+C stops it and gives back every job it held. A second `uv run tnl` while one runs is refused (one instance per database).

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
| `uv run tnl sources sync` | Writes the registry (`src/tnl/data/sources.toml`) into the database and schedules every runnable source |
| `uv run tnl sources list` | Every source with its state, reason and counts |
| `uv run tnl sources run <key> [--inline]` | Queues one run for the server, or runs it here with `--inline` (no server may be running) |
| `uv run tnl sources replay-rejected` | Stores rejected records that the connector can now read |
| `uv run tnl queue counts` | Jobs per kind and state (queued, leased, done, dead) |
| `uv run tnl queue run` | Runs queued jobs until none is left, without the API |
| `uv run tnl db upgrade` / `uv run tnl db check` | Migrates the database; reports integrity problems (prints nothing when there are none) |
| `uv run tnl fetch <url> [--out FILE] [--head]` | Fetches one URL politely (User-Agent `tnl/0.1`) and saves the raw answer |
| `uv run tnl openapi --out openapi.json` | Rewrites the API description in `server/openapi.json`. A test fails when the file is out of date |
| `uv run tnl smoke` | Checks SQLite (WAL, FTS5, the WAL-reset fix), `sqlite-vec`, and local embeddings on this machine |
| `uv run tnl probe` | Calls every source endpoint in `src/tnl/data/probe_targets.toml` once and writes a report |
| `uv run tnl e0 --backends ollama,codex,agy,claude` | Screens ten sample items on each AI backend. Subscription tools get one call each. `claude` is refused until `claude_billing_confirmed = true` |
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

## Settings

Settings live in `var/config.toml` (git-ignored), one `name = value` per line, or in an environment variable `TNL_<NAME>` (for example `TNL_GITHUB_TOKEN`), which wins over the file. Keys and the contact address are never written anywhere else: not in the repository, a log, a stored record or an error.

| Setting | Default | Effect |
|---|---|---|
| `port` | `8600` | The server's port on `127.0.0.1` |
| `github_token` | none | Raises the app's GitHub budget from 50 to 4,000 requests an hour. Without it, the GitHub sources read slowly and defer, which costs time, not items |
| `stackexchange_key` | none | A larger Stack Exchange quota |
| `contact_email` | none | Sources that need a contact address stay off until it is set |
| `sam_key`, `regulations_key`, `uspto_key`, `epo_key`, `nexar_key` | none | The sources marked "needs key" stay off until their key is set |
| `claude_billing_confirmed` | `false` | Every Claude call is refused until you set this, after confirming how its cost is billed |
| `codex_daily_calls`, `codex_daily_items`, `codex_hours` | 5, 50, (1, 7) | Codex caps per local day and the local hours for scheduled calls |
| `claude_daily_calls`, `claude_daily_items` | 6, 60 | Claude caps per local day, once billing is confirmed |

A key or address shorter than 8 characters is not hidden in stored text; use the full value.

## Environment variables

| Variable | Effect |
|---|---|
| `TNL_DATA_DIR` | Moves the folder that holds `config.toml` and the database. Default `server/var` |
| `TNL_MODEL_CACHE` | Where the embedding model is cached. Default `~/.cache/tnl/fastembed` |

Variables that would make a command-line tool bill an API account (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and similar) are removed from the environment of every tool this package starts.
