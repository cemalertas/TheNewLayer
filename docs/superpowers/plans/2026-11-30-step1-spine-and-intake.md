# Step 1 — Spine and Intake Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local app that starts with `uv run tnl`, ingests technology and problem sources into one SQLite file without losing or duplicating anything across restarts and sleep, makes every item searchable and traceable, and shows it in three working screens (Inbox, Trace / Why not?, Sources).

**Architecture:** One Python process: a FastAPI app whose lifespan runs an asyncio worker over a leased `work_queue` table and a wall-clock scheduler. Connectors turn source responses into `RawRecord`s; one ingest function stores a page of records, its identity links, its trace rows and the source cursor in a single transaction. Search fuses FTS5 and `sqlite-vec` by reciprocal rank. The web app is a Vite SPA whose data views contain no styling at all: every visual decision lives in `web/src/design/`, so the design system can replace that folder later.

**Tech Stack:** Python 3.13.18, uv, SQLAlchemy 2.1 (sync), Alembic, SQLite 3.53.1 (WAL, FTS5), `sqlite-vec` 0.1.9, FastEmbed (`BAAI/bge-small-en-v1.5`), FastAPI 0.165 (its built-in `fastapi.sse`), Uvicorn, HTTPX, feedparser, BeautifulSoup. Web: Vite 8, React 19 with React Compiler, TanStack Router / Query / Virtual, Orval, Tailwind 4, React Aria Components, Biome, Vitest, npm.

**Spec:** `docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md` (Build order step 1; Architecture; Discovery subsystem: C0, Principles, Observability; Problem and demand intake; Source registry; Screens). Step 0 findings: `docs/research/step0-summary.md`, `step0-decisions.md`, `source-probes.md`, `e0-backends.md`, `local-model-benchmark.md`.

## What I checked before writing this

Run on this PC on 2026-11-30, in throwaway scripts outside the repository:

| Check | Result |
|---|---|
| SQLAlchemy 2.1.9 on the pinned Python, `sqlite-vec` loaded in a `connect` event, WAL, an external-content FTS5 table with a trigger, a `vec0` cosine table | All work together |
| Claiming a queue row with `UPDATE … WHERE id IN (SELECT … LIMIT 1) RETURNING id` | Works on SQLite 3.53.1 |
| FastAPI 0.165 ships `fastapi.sse` (`EventSourceResponse`, `ServerSentEvent` with `id`, `event`, `data`; a keep-alive comment every 15 s) | Present, so no extra SSE package |
| Embedding real abstracts (the 266 benchmark items, title plus abstract) | **55 ms per abstract** on CPU. The smoke test's 2.7 ms was for short sentences. 5,000 items take about 4.6 minutes |
| Five search queries over those 266 items, FTS5 and vectors fused with RRF (k = 60) | Four expected items at rank 1 to 3. The fifth (a paraphrase with no shared key terms) was **rank 1 by vector, rank 16 by keyword, rank 6 fused** |
| React Compiler with Vite 8 | The stable route is Babel (`@rolldown/plugin-babel` with `reactCompilerPreset`); the native one is marked experimental |
| Tools | Node 24.13.1, npm 11.8.0, uv 0.13.7. `pnpm` is not installed, so the web app uses npm |

Not checked: request parameters of each source beyond the one-page probe of step 0. Every connector task therefore starts by capturing one real response and writes its parser against that file.

## Calls I made (correct any of them)

1. **23 tables now; 17 of the spec's 28 later.** I create the 11 spec tables that step 1 or step 2 writes to, plus 12 the spine needs that the spec did not name (`source_runs`, `http_cache`, `item_sources`, `rejected_records`, `embeddings`, `embed_failures`, `events`, `missed_items`, two screen batch tables, the LLM cache and backend state). Each of the other 17 is added by the step that first writes it: `benchmark_cases`, `benchmark_runs` (step 2); `problems` (with clustering, step 2 or 4); `capabilities`, `capability_params`, `evidence`, `hypotheses` (step 3); `problem_params`, `matches`, `opportunities`, `feasibility_sheets`, `ip_flags` (step 4); `theses`, `triggers`, `experiments`, `decisions`, `outcomes` (step 5). Reason: a table with no writer and no reader is an untested guess, and the gate may change those designs. Cost if wrong: one migration each.
2. **The ported scrapers keep BeautifulSoup.** The spec's stack names Selectolax and Trafilatura. The ported tests call BeautifulSoup directly, so a rewrite would make "ported tests pass" meaningless. Neither library is added in step 1.
3. **Deferred sources, each with its reason.** All of them have a registry row in state `planned`, `needs_key` or `blocked`, so the Sources screen lists them with that reason and none is silently missing:
   - *FDA MAUDE:* millions of reports a year, weeks of reporting lag, and no device area has been chosen. It is an archive, so nothing is lost by waiting. Needs your choice of device areas. Step 0's summary named openFDA among the first problem connectors, so this departs from it.
   - *SAM.gov, regulations.gov:* need a free key from you.
   - *EU funding calls:* the request shape is still a guess (0 records in the probe).
   - *OpenAlex, Crossref, Semantic Scholar enrichment; PyPI, crates.io, GH Archive:* nothing in step 1 reads citations or adoption counts. Step 1 links by the identifiers the sources themselves carry. They arrive with the re-entrant queue (C6).
   - *arXiv OAI-PMH harvest:* only its `Identify` call was probed. Daily intake uses the probed API. History for the benchmark is step 2's task.
   - *Playwright scraper:* optional extra, as the spec says. Not ported now.
   - *OpenReview, SBIR, FCC, DBLP, EUR-Lex:* blocked in step 0.
4. **Lists the spec left open are proposals in two registry files**, for you to edit: the arXiv category whitelist (Task 8), 15 release and 12 issue repositories (Task 11), 8 Stack Exchange sites (Task 13), 12 outlets for the attention panel (Task 10).
5. **`uv run tnl` with no arguments starts the server** (the spec's start command). Today it prints usage; that test changes.
6. **Jobs run at least once; handlers are idempotent.** "No lost or duplicated job" is delivered as: a killed job runs again, and running it twice stores nothing twice. A queue cannot give exactly-once execution across a kill.
7. **Live progress is read from an `events` table**, written in the same transaction as the change it reports, and polled by the SSE endpoint twice a second. Replay after a reconnect or restart is the same code path. Cost: up to 0.5 s delay.
8. **Search acceptance is "expected item within the first 10 fused results", fixed now.** I ran the five queries before fixing this; with "first 5" one would fail at rank 6. That item was the best vector match. Plain rank fusion can bury a result that only one channel finds, which is the kind of miss you worry about. Every hit therefore carries its rank in each channel, and step 2's E1 must compare fusion against per-channel quotas.
9. **The governor is built in step 1 although step 1 calls no AI model.** It is what enforces "no Claude call until the billing answer", so it exists before any caller does.
10. **Raw source records are kept, compressed.** Parsers are written against one captured response each. If a parser dropped a field, the stored record allows a rebuild without refetching. Estimated 1 to 2 GB a year; measured in Task 24.
11. **Codex scheduled hours are 01:00 to 07:00 local**, standing in for "outside your working hours". One setting.
12. **The demand ladder is not computed yet.** Step 1 stores the evidence rows with every field the ladder needs. Levels need problems, and problems need clustering, which is later. Open question for then: "≥3 independent authors and domains" read literally needs three different sites, which step 1's sources rarely give.
13. **No Playwright tests in step 1.** The spec asks for them in steps 6 and 7, and the browser download is about 170 MB. The interface is checked in the browser pane instead.
14. **Federal Register is read as a feed of every proposed and final rule**, not as the dates of up to 20 watched acts, as the spec has it. No list of acts exists yet, and the feed is where you would find the acts to watch. Watched acts and their triggers belong to step 5.
15. **Claude stays shut for every call until you confirm billing, including calls you start yourself from the app.** Step 0 set its starting cap to 0; the caps of 6 calls and 60 items apply only after `claude_billing_confirmed` is set.
16. **One instance at a time.** A lock file in the data folder stops a second `tnl` server or worker from starting, because a second worker would take over the first one's running jobs.

## Reviews of this plan

| Review | By | Found | State |
|---|---|---|---|
| First | Claude Opus helper, read-only | 2 blockers, 25 important, 17 minor | Fixed before the first commit |
| Second, of those corrections | Codex (gpt-6.2-sol, high effort), read-only | 9 blockers, 42 important, 4 minor | Fixed in this revision |

The second review's largest finding was structural. A cursor written only with a run's last page could be stuck for good behind a page cap or a request budget, and each repair of one connector opened the same hole in another. Task 7 now keeps two positions per source, the coverage cursor and a resume position saved with every page, and states nine paging rules that every connector follows. The queue likewise counts failures, interrupted leases and deferrals apart.

This second set of corrections has had no whole-plan review. Instead, the task reviews of Tasks 3, 4, 5, 7 and of every connector use Task 7's rules as their checklist, on code and tests, where a loss path can be shown and not only argued.

## Global Constraints

- CPython 3.13.18 from `server/.python-version`; `uv` only. No Docker, Redis, Celery or Postgres. One process, one SQLite file, bound to `127.0.0.1` and nothing else.
- Every database connection is opened by `tnl.db.Database`, which calls `tnl.sqlite_guard.require_wal_safe()` first. No other module calls `sqlite3.connect` or `create_engine` (step 0's `smoke.py` is exempt).
- No pay-per-token API billing. Step 1 code makes no AI call outside tests with fake backends. The app makes no Claude CLI call, scheduled or on demand, until `claude_billing_confirmed` is true; only the owner sets it.
- Outbound HTTP: User-Agent `tnl/0.1`. Never the owner's name, email address or the project's name in a URL, header or body. A source that requires a contact address stays in state `needs_contact` and is never called until `contact_email` is set.
- Keys and the contact address live only in `server/var/config.toml` (git-ignored) or `TNL_*` environment variables. Never in the repository, a fixture or a log line.
- Tests never use the network: `httpx.MockTransport` and fakes only. Real requests happen only in the capture steps (the requests a task names, at most three per source, through `tnl fetch`), in each connector task's one live run, and in Task 24.
- No file over 100 MB is downloaded without asking the owner. Playwright browsers are not installed.
- Nothing is discarded: no code path deletes or overwrites an item, its first text, a trace row, an observation or a run record. `events` and `http_cache` are transport copies and may be pruned.
- A source is never retired or disabled automatically. A failing source keeps being retried with backoff and shows as failing.
- A source cursor advances only in the transaction that stores the records it covers, and only past what has been read completely (Task 7's paging rules).
- All timestamps are timezone-aware UTC. Functions that depend on time take `now: datetime`.
- TDD: the failing test first. Before every commit: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, all clean. For `web/`: `npm run check`.
- Git: commit on branch `v2` only. No push, merge, branch creation or deletion, or history rewrite. No AI attribution in any commit message (no co-author trailer, no "Generated with" line), including commits made by helpers.
- `Backend/`, `Frontend/` and `docker-compose.yaml` are read-only. `tnl label`, `tnl bench-screen` and `server/bench/` are not changed; `uv run tnl label` must keep working at every commit.
- Windows 11 is the target; code must also run on Linux.
- In `web/src/features/` and `web/src/routes/` no file contains `className`, `style` or a colour. Visual decisions live in `web/src/design/` only.
- Visual design never blocks a task of phases A to E.

## Review Focus

1. **A source answers HTTP 200 with an error document, or with an empty page where records were promised** (bioRxiv's date error; arXiv's empty page). The run is recorded as failed, the cursor does not move, and Sources shows the error. It never reads "ok, 0 new". (Tasks 7, 8, 9)
2. **The PC sleeps or is off for hours or days.** On wake each schedule runs once, and the connector's cursor covers the whole gap. Where a source cannot serve the past (a front-page snapshot), the gap is shown as a gap. (Tasks 4, 8, 17)
3. **The process is killed in the middle of a run.** After restart: no job stays leased, no item is stored twice, and no cursor is ahead of the stored records. (Tasks 4, 7)
4. **The same work arrives from two sources, or twice with different forms of its identifier** (`arXiv:2611.01234v2`, an `abs` URL, the `10.48550/arXiv.…` DOI, a repository URL ending in `.git`). One item, every sighting recorded. (Tasks 6, 7)
5. **The embedding model cannot load, or one batch fails.** Items are still stored and found by keyword, the missing vectors show as a backlog, and search says that the vector half was not used. No item is marked embedded without a vector. (Tasks 15, 16)

## File map

```
server/src/tnl/
  clock.py            utcnow()
  config.py           Settings, load_settings
  db/__init__.py      Database (guard, engines, pragmas, sqlite-vec), run_db
  db/models.py        every table of step 1
  db/migrate.py       upgrade, check, backup before migrating; `tnl db`
  migrations/         Alembic env and versions/0001_spine.py
  queue.py            leased work queue
  events.py           event outbox for live progress
  worker.py           Worker, JobControl, RetryLater; `tnl queue`
  scheduler.py        schedules that catch up after sleep
  runtime.py          builds everything once: Runtime, build_runtime
  fetch/throttle.py   HostThrottle (moved from probe.py), HourlyBudget
  fetch/client.py     PoliteTransport, Fetcher; `tnl fetch`
  ids.py              identifier normalisation and extraction
  ingest.py           RawRecord, store_page
  registry.py         load_registry, sync_registry
  intake.py           run_source, the `source.fetch` handler; `tnl sources`
  connectors/         base.py and one module per source
  scrapers/           ported legacy scrapers
  embed.py            Embedder, embed_missing
  search.py           keyword, vector, RRF
  trace.py            build_trace, why_not, missed log, screen batches
  llm/governor.py     caps, pause on limit, cache
  api/                app.py, schemas.py, routes
  serve.py            `tnl serve`, `tnl openapi`
  data/sources.toml   API sources      data/outlets.txt   RSS panel
web/src/
  design/tokens.css   the only place with colours, type and spacing values
  design/ui/          presentational primitives
  api/                generated client, event stream hook
  features/           inbox/, trace/, sources/: data views, no styling
  routes/             route files
```

---

## Phase A — Spine

### Task 1: Settings and database layer

**Files:**
- Create: `server/src/tnl/clock.py`, `server/src/tnl/config.py`, `server/src/tnl/db/__init__.py`, `server/tests/test_config.py`, `server/tests/db/__init__.py`, `server/tests/db/test_database.py`
- Modify: `server/pyproject.toml` (add `sqlalchemy>=2.1`, `alembic>=1.20`)

**Interfaces:**
- Produces:

```python
# tnl.clock
def utcnow() -> datetime                      # timezone-aware UTC

# tnl.config
@dataclass(frozen=True)
class Settings:
    data_dir: Path                            # default <server>/var
    db_path: Path                             # default data_dir / "tnl.db"
    port: int = 8600
    worker_concurrency: int = 4
    contact_email: str | None = None
    github_token: str | None = None
    stackexchange_key: str | None = None
    sam_key: str | None = None
    regulations_key: str | None = None
    uspto_key: str | None = None
    epo_key: str | None = None
    nexar_key: str | None = None
    claude_billing_confirmed: bool = False
    codex_daily_calls: int = 5
    codex_daily_items: int = 50
    codex_hours: tuple[int, int] = (1, 7)     # local hours, start inclusive, end exclusive
    claude_daily_calls: int = 6
    claude_daily_items: int = 60
HOST = "127.0.0.1"                            # a constant, not a setting
def load_settings(env: Mapping[str, str] | None = None, config_file: Path | None = None) -> Settings

# tnl.db
class Database:
    def __init__(self, path: Path, *, load_vec: bool = True) -> None
    vec_available: bool
    def read(self) -> ContextManager[Session]     # query_only connection
    def write(self) -> ContextManager[Session]    # one writer at a time, BEGIN IMMEDIATE; commit on exit, rollback on error
    def dispose(self) -> None
async def run_db[T](fn: Callable[[], T]) -> T     # asyncio.to_thread
```

- `load_settings` reads `<data_dir>/config.toml` if present (same field names), then `TNL_<FIELD>` variables, which win. `TNL_DATA_DIR` moves the folder.

- [ ] **Step 1: Write the failing tests.**

```python
# tests/test_config.py
def test_defaults_point_at_server_var(): ...            # db_path.name == "tnl.db", port == 8600
def test_env_overrides_file(tmp_path):                  # file says port 1, env TNL_PORT=9 -> 9
def test_claude_billing_defaults_to_false(): assert load_settings(env={}).claude_billing_confirmed is False
def test_unknown_key_in_file_is_an_error(tmp_path): ... # raises ValueError naming the key

# tests/db/test_database.py
def test_guard_runs_before_the_file_is_created(tmp_path, monkeypatch):
    monkeypatch.setattr("tnl.db.require_wal_safe", lambda: (_ for _ in ()).throw(UnsafeSQLiteError("x")))
    with pytest.raises(UnsafeSQLiteError): Database(tmp_path / "a.db")
    assert not (tmp_path / "a.db").exists()
def test_pragmas(tmp_path):                             # journal_mode wal, foreign_keys 1, busy_timeout 5000, synchronous 1
def test_vec_loads_and_extension_loading_is_off_again(tmp_path): ...
def test_vec_failure_is_recorded_not_raised(tmp_path, monkeypatch):   # sqlite_vec.load raises -> vec_available is False
def test_eight_threads_write_without_lock_errors(tmp_path):          # 8 threads x 100 inserts -> 800 rows, no OperationalError
def test_read_session_cannot_write(tmp_path):           # INSERT in db.read() raises
def test_write_rolls_back_on_exception(tmp_path): ...
def test_reader_is_not_blocked_by_an_open_write(tmp_path): ...
```

- [ ] **Step 2: Run.** `cd server && uv run pytest tests/test_config.py tests/db -v` → FAIL (modules missing).
- [ ] **Step 3: Implement.** Two engines on one file: a write engine used under a process-wide `threading.Lock`, which emits `BEGIN IMMEDIATE`, and a read engine with `PRAGMA query_only=ON`. Pragmas on every connection: `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `synchronous=NORMAL`. Load `sqlite-vec` per connection as `smoke._load_vec` does. Use SQLAlchemy's documented pysqlite recipe for explicit `BEGIN`.
- [ ] **Step 4: Verify.** Tests pass; `ruff`, `ruff format --check`, `mypy` clean.
- [ ] **Step 5: Commit.** `git add server && git commit -m "Add settings and the database layer with the WAL guard"`

---

### Task 2: Schema and migrations

**Files:**
- Create: `server/src/tnl/db/models.py`, `server/src/tnl/db/migrate.py`, `server/src/tnl/migrations/env.py`, `server/src/tnl/migrations/script.py.mako`, `server/src/tnl/migrations/versions/0001_spine.py`, `server/tests/conftest.py`, `server/tests/db/test_schema.py`
- Modify: `server/src/tnl/cli.py` (`COMMAND_MODULES` gains `tnl.db.migrate`), `server/pyproject.toml` (package the migrations folder)

**Interfaces:**
- Consumes: `Database`, `Settings`.
- Produces: the models below (class name → table), `UtcDateTime` (a type that stores ISO-8601 UTC text, returns aware datetimes and rejects naive ones), `upgrade(db: Database, *, backup_dir: Path | None = None) -> str` (returns the head revision; runs Alembic on a connection of `db`, handed to `env.py` in `config.attributes`, so no second engine exists and the guard has already run; copies the file with `VACUUM INTO` before applying a pending migration to a non-empty database), `check(db: Database, *, now: datetime) -> list[str]` (problems found: FTS row count differs from `items`, `item_vec` rows without an `embeddings` row, leased jobs whose `lease_until` is past, `source_runs` rows still `running`).
- CLI: `tnl db upgrade [--db PATH]`, `tnl db check [--db PATH]`.
- Test fixtures in `tests/conftest.py`: `db` (a migrated `Database` in `tmp_path`), `NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)`.

| Model → table | Columns (PK `id` integer unless stated) |
|---|---|
| `Source` → `sources` | `key` unique, `name`, `role` (technology, problem, linking, attention), `connector`, `config` JSON, `state` (active, trial, paused, planned, needs_key, needs_contact, blocked, retired), `state_reason` null, `owner_state` null (paused, retired), `interval_s`, `cursor` JSON null, `resume` JSON null, `consecutive_failures` default 0, `last_success_at`, `last_error`, `last_error_at`, `note`, `created_at` |
| `Item` → `items` | `source_id` FK (first source that delivered it), `kind`, `url`, `title`, `body`, `latest_text` null (title and body of the newest version, for search only), `authors` JSON, `published_at` null, `first_seen_at`, `content_hash` |
| `ItemSource` → `item_sources` | PK (`item_id`, `source_id`), `external_id`, `first_seen_at`, `last_hash`, `raw` BLOB (zlib of the JSON record); unique (`source_id`, `external_id`). One row per source that delivered the item |
| `ItemId` → `item_ids` | `item_id` FK, `scheme`, `value`, `created_at`; unique (`scheme`, `value`) |
| `Link` → `links` | `src_item_id` FK, `rel`, `dst_scheme`, `dst_value`, `dst_item_id` FK null, `source_id` FK null, `created_at`; unique (`src_item_id`, `rel`, `dst_scheme`, `dst_value`) |
| `Observation` → `observations` | `item_id` FK, `source_id` FK, `kind`, `value_num` null, `value` JSON null, `observed_at`; index (`item_id`, `kind`, `observed_at`) |
| `Trace` → `traces` | `item_id` FK, `at`, `stage`, `event`, `channel` null, `detail` JSON, `job_id` null, `batch_id` null; index (`item_id`, `id`) |
| `ScreenBatch` → `screen_batches` | `purpose` (screen, second_read, audit, rescreen), `backend`, `model`, `prompt_version`, `schema_version`, `seed`, `created_at`, `job_id` null, `llm_call_id` null |
| `ScreenBatchItem` → `screen_batch_items` | PK (`batch_id`, `item_id`), `position` |
| `ScreenResult` → `screen_results` | `batch_id` FK, `item_id` FK, `verdict` (yes, maybe, no), `claim` JSON, `created_at`; unique (`batch_id`, `item_id`) |
| `LlmCall` → `llm_calls` | `backend`, `model`, `purpose`, `prompt_version`, `cache_key`, `items`, `status` (ok, cached, limit, unavailable, output, timeout, refused), `latency_s`, `input_tokens`, `output_tokens`, `error`, `started_at`, `reset_at` null |
| `LlmCache` → `llm_cache` | PK `key`, `response` JSON, `llm_call_id`, `created_at` |
| `LlmBackendState` → `llm_backends` | PK `backend`, `paused_until` null, `pause_reason`, `manual_resume` bool |
| `WorkJob` → `work_queue` | `kind`, `payload` JSON, `dedupe_key` null, `state` (queued, leased, done, dead), `priority` default 0, `run_after`, `attempts` default 0, `max_attempts` default 5, `interrupts` default 0, `deferrals` default 0, `lease_owner` null, `lease_until` null, `last_error` null, `created_at`, `started_at` null, `finished_at` null; unique index on `dedupe_key` where `state` in (queued, leased); index (`state`, `run_after`, `priority`) |
| `Schedule` → `schedules` | `key` unique, `job_kind`, `payload` JSON, `interval_s`, `next_run_at`, `last_run_at` null, `enabled` bool |
| `SourceRun` → `source_runs` | `source_id` FK, `job_id` null, `started_at`, `finished_at` null, `outcome` (running, ok, partial, failed), `pages`, `records_seen`, `items_new`, `items_seen_again`, `versions`, `rejected`, `available` null, `window_from` null, `window_to` null, `error` null |
| `RejectedRecord` → `rejected_records` | `source_id` FK, `run_id` null, `at`, `reason`, `raw` BLOB (zlib of the JSON record), `resolved_at` null |
| `HttpCache` → `http_cache` | PK `url`, `etag`, `last_modified`, `updated_at` |
| `Embedding` → `embeddings` | PK (`item_id`, `model`), `revision`, `dim`, `vector` BLOB (float32), `text_hash`, `created_at` |
| `EmbedFailure` → `embed_failures` | PK (`item_id`, `model`), `failures`, `last_failed_at`, `error` |
| `DemandEvidence` → `demand_evidence` | `item_id` FK, `kind` (statement, quantity, posted_budget, commitment), `quote`, `url`, `content_hash`, `author_key` null, `domain`, `observed_at`, `quantity_value` null, `quantity_unit` null, `entered_by` (system, owner); unique (`item_id`, `kind`, `content_hash`) |
| `MissedItem` → `missed_items` | `reference`, `scheme` null, `value` null, `note`, `noted_at`, `failing_stage` |
| `Event` → `events` | `id` AUTOINCREMENT, `at`, `type`, `data` JSON |

Virtual tables, created by raw SQL in the migration and ignored by Alembic's autogenerate:
- `items_fts`: `fts5(title, body, latest_text, content='items', content_rowid='id', tokenize='porter unicode61 remove_diacritics 2')`, kept in step by insert, update and delete triggers on `items`.
- `item_vec`: `vec0(item_id integer primary key, embedding float[384] distance_metric=cosine)`. Created only when `sqlite-vec` loaded; `embeddings` is the canonical store and `item_vec` an index over it (Task 15 can rebuild it).

Everything specific to SQLite stays in three places, so the schema remains portable to Postgres: these two virtual tables, `tnl.db` and `tnl.search`.

- [ ] **Step 1: Write the failing tests** in `tests/db/test_schema.py`:

```python
def test_upgrade_creates_every_table(tmp_path):         # the 23 names above, items_fts and item_vec
def test_upgrade_twice_is_a_no_op(tmp_path): ...
def test_models_match_the_migration(db):                # alembic compare_metadata reports no difference (virtual and shadow tables excluded)
def test_fts_follows_inserts(db):                       # insert an Item -> MATCH finds it
def test_two_active_jobs_cannot_share_a_dedupe_key(db): # IntegrityError; a done job with that key does not block
def test_naive_datetime_is_rejected(db): ...
def test_datetime_round_trips_as_aware_utc(db): ...
def test_upgrade_backs_up_a_non_empty_database(tmp_path): ...   # a second migration stub applied -> one file in backup_dir
def test_check_reports_fts_drift(db): ...
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the models, the hand-written migration `0001_spine`, and `migrate.py` with a programmatic Alembic `Config` (`script_location` is the packaged folder; no `alembic.ini`).
- [ ] **Step 4: Verify** → pass, lint and types clean. `uv run tnl db upgrade` creates `var/tnl.db`; `uv run tnl db check` prints nothing and returns 0.
- [ ] **Step 5: Commit.** `git commit -m "Add the step 1 schema and migrations"`

---

### Task 3: Work queue and event outbox

**Files:**
- Create: `server/src/tnl/queue.py`, `server/src/tnl/events.py`, `server/tests/test_queue.py`, `server/tests/test_events.py`

**Interfaces:**
- Consumes: `WorkJob`, `Event`, the `db` fixture.
- Produces:

```python
# tnl.queue — every function takes an open write Session and never commits
MAX_INTERRUPTS = 5; MAX_DEFERRALS = 500
@dataclass(frozen=True)
class Job: id: int; kind: str; payload: dict[str, Any]; attempts: int; max_attempts: int; lease_owner: str
def enqueue(s, kind: str, payload: dict[str, Any], *, now: datetime, dedupe_key: str | None = None,
            priority: int = 0, run_after: datetime | None = None, max_attempts: int = 5) -> int | None
def active_job_id(s, dedupe_key: str) -> int | None                    # the queued or leased job holding that key
def claim(s, *, owner: str, now: datetime, lease_s: float = 300.0, kinds: Sequence[str] | None = None,
          limit: int = 1, exclude: Collection[int] = ()) -> list[Job]
def heartbeat(s, job_id: int, *, owner: str, now: datetime, lease_s: float = 300.0) -> bool
def complete(s, job_id: int, *, owner: str, now: datetime) -> bool
def fail(s, job_id: int, *, owner: str, now: datetime, error: str) -> str        # "queued" | "dead" | "lost"
def defer(s, job_id: int, *, owner: str, now: datetime, run_after: datetime, reason: str) -> str   # "queued" | "dead" | "lost"
def release(s, job_id: int, *, owner: str, now: datetime) -> bool                 # give a job back at shutdown; counts nothing
def release_stale(s, *, now: datetime, keep_owner: str | None = None) -> int
def backoff_s(attempts: int) -> float                                             # min(60 * 2 ** (attempts - 1), 3600)
def counts(s) -> dict[str, dict[str, int]]                                        # kind -> state -> n

# tnl.events
def emit(s, type: str, data: dict[str, Any], *, now: datetime) -> None            # in the caller's transaction
def read_since(s, last_id: int, *, limit: int = 500) -> list[Event]
def bounds(s) -> tuple[int, int]                                                  # (oldest id, newest id); (0, 0) when empty
def prune(s, *, now: datetime, keep_hours: int = 24, keep_rows: int = 20_000) -> int
```

Rules. A job has three counters, and they are never mixed:
- **`attempts` counts handler failures.** Only `fail` raises it. `fail` adds one; at `attempts >= max_attempts` the job goes to `dead` and emits `job.dead`; otherwise it is queued again with `run_after = now + backoff_s(attempts)`.
- **`interrupts` counts leases that ended with their process.** It rises when `release_stale` requeues a job and when `claim` takes a job whose lease has lapsed. A job that reaches `MAX_INTERRUPTS` goes to `dead` with the error `interrupted 5 times` (a job that kills the process must not run for ever). An interrupted lease never spends an attempt, so a job killed during its last attempt runs again.
- **`deferrals` counts `defer` calls.** A job deferred `MAX_DEFERRALS` times goes to `dead` with the error `deferred 500 times`: this bounds a job that keeps continuing itself.
- `claim` takes queued jobs with `run_after <= now`, and leased jobs whose `lease_until < now`, never an id in `exclude` (the ids the calling worker is still running, so a worker whose lease lapsed while the PC slept does not start its own job a second time). It orders by `priority` descending, then `id`, and sets `started_at`.
- `complete`, `fail`, `heartbeat`, `defer` and `release` change nothing and return false (or `"lost"`) when the lease is no longer the caller's.
- `enqueue` returns `None` when a queued or leased job has the same `dedupe_key`; `active_job_id` then gives that job.
- `release_stale` requeues every leased job that is not `keep_owner`'s, whatever its lease time. Only a process that holds the instance lock of Task 4 calls it, so every such lease belongs to a dead process.

- [ ] **Step 1: Write the failing tests.**

```python
def test_claim_is_exclusive(db):                        # two owners, one job -> exactly one gets it
def test_claim_respects_run_after_and_priority(db): ...
def test_claim_skips_excluded_ids(db): ...
def test_expired_lease_is_claimable_again(db):          # lease 300 s; claim at now+301 by another owner succeeds;
    ...                                                 # interrupts == 1, attempts == 0
def test_late_worker_cannot_complete_a_job_it_lost(db): # complete() by the first owner returns False, state stays leased
def test_fail_requeues_with_backoff_then_dies(db):      # max_attempts=2: first fail -> "queued", attempts == 1,
    ...                                                 # run_after == now+60; second -> "dead" and a job.dead event
def test_interrupted_final_attempt_is_not_lost(db):     # attempts == max_attempts - 1, leased, release_stale ->
    ...                                                 # claimable, attempts unchanged
def test_poison_job_dies_after_five_interrupts(db): ...
def test_defer_spends_no_attempt_and_is_bounded(db):    # attempts unchanged; the 500th defer -> "dead"
def test_release_counts_nothing(db): ...                # attempts, interrupts and deferrals unchanged, state queued
def test_dedupe_blocks_active_duplicates_only(db):      # second enqueue -> None and active_job_id gives the first;
    ...                                                 # after complete() a third enqueue returns a new id
def test_release_stale_requeues_other_owners(db): ...
def test_emit_rolls_back_with_its_transaction(db): ...
def test_read_since_is_ordered_and_bounded(db): ...
def test_prune_keeps_recent_rows(db): ...
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** `claim` is one `UPDATE … WHERE id IN (SELECT …) RETURNING` statement.
- [ ] **Step 4: Verify** → pass, clean.
- [ ] **Step 5: Commit.** `git commit -m "Add the leased work queue and the event outbox"`

---

### Task 4: Worker, scheduler and the restart proof

**Files:**
- Create: `server/src/tnl/worker.py`, `server/src/tnl/scheduler.py`, `server/src/tnl/runtime.py`, `server/tests/test_worker.py`, `server/tests/test_scheduler.py`, `server/tests/test_runtime.py`, `server/tests/test_restart.py`
- Modify: `server/src/tnl/cli.py` (`COMMAND_MODULES` gains `tnl.worker`)

**Interfaces:**
- Consumes: Task 3's queue and events functions; `Database`, `Settings`, `utcnow`, `upgrade`.
- Produces:

```python
# tnl.worker
class RetryLater(Exception):
    def __init__(self, delay_s: float, reason: str) -> None
class JobControl:
    async def heartbeat(self) -> None
Handler = Callable[[Job, JobControl], Awaitable[None]]
class Worker:
    def __init__(self, db: Database, handlers: Mapping[str, Handler], *, owner: str | None = None,
                 clock: Callable[[], datetime] = utcnow, concurrency: int = 4, poll_s: float = 1.0,
                 lease_s: float = 300.0, kind_limits: Mapping[str, int] | None = None) -> None
    async def run(self, stop: asyncio.Event, *, grace_s: float = 10.0) -> None
    async def run_until_idle(self) -> int                  # for tests and `tnl queue run`; returns jobs finished
def selftest_handlers(db: Database) -> dict[str, Handler]  # {"selftest.mark": ...}

# tnl.scheduler
@dataclass(frozen=True)
class ScheduleSpec: key: str; job_kind: str; payload: dict[str, Any]; interval_s: int
def sync_schedules(s, wanted: Sequence[ScheduleSpec], *, now: datetime) -> None
def tick(s, *, now: datetime) -> int
class Scheduler:
    def __init__(self, db: Database, *, clock: Callable[[], datetime] = utcnow, tick_s: float = 30.0) -> None
    async def run(self, stop: asyncio.Event) -> None

# tnl.runtime
class InstanceRunningError(RuntimeError): ...
def instance_lock(db_path: Path) -> ContextManager[None]   # exclusive OS lock on "<resolved db path>.lock"; gone when the process ends
@dataclass
class Runtime:
    settings: Settings; db: Database; handlers: dict[str, Handler]; worker: Worker; scheduler: Scheduler
    def recover(self) -> None                              # release_stale; later tasks add to it
def build_runtime(settings: Settings) -> Runtime           # opens the Database, migrates, syncs schedules; no recovery
def all_schedules(runtime: Runtime, s) -> list[ScheduleSpec]   # the one list sync_schedules ever receives
```

- CLI: `tnl queue run [--db PATH]` (worker only, exits when idle), `tnl queue selftest --jobs N --sleep S [--db PATH]` (enqueues `selftest.mark` jobs), `tnl queue counts [--db PATH]`.

Rules:
- **One instance.** The lock is named after the resolved database path, so two processes on one database always meet the same lock, whatever their data folders. `tnl serve`, `tnl queue run` and `tnl sources run --inline` take it before they touch the database, hold it for their whole life, and only then call `Runtime.recover()`. A second one says which lock it found and exits with code 3. Commands that only read or only enqueue take no lock and never call `recover`. The worker itself never calls `release_stale`.
- A handler that returns → `complete`. `RetryLater` → `defer`. Any other exception → `fail` with the exception's type and message. No handler for the kind → the job goes to `dead` with `no handler for kind <kind>`. The worker heartbeats each running job every `lease_s / 3` and passes the ids it is running as `exclude` to `claim`.
- **Shutdown.** When `stop` is set the worker claims nothing more, waits up to `grace_s` for running handlers, cancels the rest and gives their jobs back with `queue.release`. After a clean stop no job is leased.
- `selftest.mark` payload `{"token": str, "sleep_s": float}`: emits `selftest.start` in its own transaction, sleeps outside any transaction, then in a second transaction emits `selftest.done` with the token unless one exists already.
- `tick`: for each enabled schedule with `next_run_at <= now`, call `enqueue(job_kind, payload, dedupe_key="schedule:" + key)`. When a job was enqueued, set `last_run_at = now`, `next_run_at = now + interval_s`. **When the key is still held by an active job the schedule is left due**, so the next tick tries again and one run follows as soon as the active one ends: a job that began before the PC slept does not swallow the run that was due after it. One job however long the gap was: catching up is the cursor's work, not the schedule's.
- `sync_schedules` upserts by key, disables every key it is not given, and never changes `next_run_at` of an existing key. A new key gets `next_run_at = now + (crc32(key) % min(interval_s, 600))` seconds, so sources do not all start at once. Because it disables what it is not given, it is only ever called with `all_schedules(...)`; later tasks add their schedules to that function.
- `build_runtime` in this task opens the `Database`, calls `upgrade(db)`, registers `selftest.mark`, defines the `events.prune` handler (it calls `events.prune`) with an hourly schedule of that name, and calls `sync_schedules` once.

- [ ] **Step 1: Write the failing tests.**

```python
# test_worker.py
async def test_handler_success_completes_the_job(db): ...
async def test_exception_requeues_with_backoff(db): ...
async def test_retry_later_defers_without_spending_an_attempt(db): ...
async def test_unknown_kind_goes_dead_with_a_reason(db): ...
async def test_poison_job_does_not_block_the_others(db):        # 1 always-raising job + 5 good ones -> 5 done, 1 dead
async def test_concurrency_and_kind_limits_are_respected(db):   # kind_limits={"slow": 1}: never two "slow" at once
async def test_long_job_keeps_its_lease_by_heartbeat(db): ...   # fake clock past lease_s; a second worker cannot claim it
async def test_worker_does_not_reclaim_a_job_it_is_still_running(db): ...   # fake clock past the lease, no heartbeat: ran once
async def test_stop_gives_running_jobs_back(db): ...            # stop during a long handler -> state queued, nothing counted

# test_scheduler.py
def test_tick_enqueues_a_due_schedule_once(db): ...
def test_tick_after_long_sleep_enqueues_once(db):               # interval 3600, next_run_at = T; tick(now=T+9h) -> 1 job;
    ...                                                         # next_run_at == T+9h+3600; a second tick at T+9h -> 0
def test_tick_while_the_previous_job_is_active_leaves_the_schedule_due(db):
    ...                                                         # no second job, next_run_at unchanged; after complete(),
                                                                # the next tick enqueues one
def test_sync_keeps_next_run_at_of_existing_keys(db): ...
def test_sync_disables_removed_keys(db): ...

# test_runtime.py
def test_second_instance_is_refused(tmp_path): ...              # InstanceRunningError while the first lock is held
def test_lock_follows_the_database_not_the_data_folder(tmp_path): ...   # two data folders, one db path -> refused
def test_recover_releases_leases_of_a_dead_owner(tmp_path): ...
def test_build_runtime_does_not_recover(tmp_path): ...          # a leased job is still leased after build_runtime
def test_runtime_syncs_one_combined_schedule_list(tmp_path): ...

# test_restart.py  (real processes, real kill)
def test_kill_and_restart_loses_and_duplicates_nothing(tmp_path):
    # tnl db upgrade --db X; tnl queue selftest --db X --jobs 40 --sleep 0.5
    # start the worker as [sys.executable, "-c", "from tnl.cli import main; raise SystemExit(main([...]))"],
    #   so that the killed process is the worker itself and not a `uv` wrapper
    # poll the database every 20 ms; when at least 4 selftest.done events exist and there are more
    #   selftest.start than selftest.done events (a job is inside its sleep), Popen.kill() at once
    # start the worker again and wait for exit 0
    # then: 40 jobs in state done, none leased or queued; exactly 40 selftest.done events, one per token;
    #       at least 41 selftest.start events (a job really ran twice); interrupts >= 1 on at least one job
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Handlers do their database work through `run_db`. The lock uses `msvcrt.locking` on Windows and `fcntl.flock` elsewhere.
- [ ] **Step 4: Verify** → pass, clean. Run `test_restart.py` five times in a row; all five pass.
- [ ] **Step 5: Commit.** `git commit -m "Add the worker, the scheduler and a kill-and-restart test"`

---

### Task 5: Shared fetcher

**Files:**
- Create: `server/src/tnl/fetch/__init__.py`, `server/src/tnl/fetch/throttle.py`, `server/src/tnl/fetch/client.py`, `server/tests/fetch/__init__.py`, `server/tests/fetch/test_client.py`, `server/tests/fetch/test_throttle.py`
- Modify: `server/src/tnl/probe.py` (import `HostThrottle` and `USER_AGENT` from `tnl.fetch.throttle`; keep the names importable from `tnl.probe`), `server/src/tnl/cli.py` (`COMMAND_MODULES` gains `tnl.fetch.client`), `server/src/tnl/runtime.py` (`Runtime.fetcher`)

**Interfaces:**
- Consumes: `Database`, `HttpCache`.
- Produces:

```python
# tnl.fetch.throttle
USER_AGENT = "tnl/0.1"
class HostThrottle: ...                        # moved; gains reserve(host) -> float, which books the host's next
                                               # slot in one step and returns how long to wait
class HourlyBudget:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None
    def take(self, host: str, per_hour: int) -> float | None      # None = allowed; else seconds until a slot frees

# tnl.fetch.client
@dataclass(frozen=True)
class HostPolicy: min_interval_s: float = 3.0; hourly_budget: int | None = None
DEFAULT_POLICIES: dict[str, HostPolicy] = {
    "api.github.com": HostPolicy(1.0, 50), "api.stackexchange.com": HostPolicy(1.0, 12),
    "hn.algolia.com": HostPolicy(1.0), "hacker-news.firebaseio.com": HostPolicy(0.2),
}                                              # every other host: 3 s, no budget
class FetchError(Exception): outcome: str; http_status: int | None; url: str
class TooLargeError(FetchError): ...
class BudgetExhaustedError(FetchError): retry_in_s: float
@dataclass(frozen=True)
class FetchResult:
    url: str; status: int; headers: Mapping[str, str]; body: bytes; not_modified: bool; elapsed_s: float
    validators: tuple[str | None, str | None]      # (ETag, Last-Modified) of this answer
    def json(self) -> Any
    def text(self) -> str
class PoliteTransport(httpx.AsyncBaseTransport): ...   # throttle, hourly budget and a raw byte cap on any client built on it
class Fetcher:
    def __init__(self, *, db: Database | None = None, policies: Mapping[str, HostPolicy] | None = None,
                 transport: httpx.AsyncBaseTransport | None = None, max_bytes: int = 20_000_000,
                 timeout_s: float = 30.0, retries: int = 3, github_token: str | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None
    client: httpx.AsyncClient                  # shared; follow_redirects, max_redirects=5
    strict_client: httpx.AsyncClient           # same transport; an answer that is not HTTP 200 raises FetchError
    async def get(self, url: str, *, params: Mapping[str, str] | None = None,
                  headers: Mapping[str, str] | None = None, conditional: bool = False,
                  max_bytes: int | None = None) -> FetchResult
    async def post_json(self, url: str, body: Any, *, max_bytes: int | None = None) -> FetchResult
    async def head(self, url: str) -> FetchResult
    async def aclose(self) -> None
```

- CLI: `tnl fetch URL --out FILE [--post-json FILE]` saves the raw body through the fetcher; `tnl fetch URL --head` prints the status and headers. Capture steps use it.

Rules:
- `outcome` values: `http_error`, `unexpected_status`, `timeout`, `too_large`, `redirect_loop`, `budget`, `error`.
- `PoliteTransport` calls `HostThrottle.reserve` before it sleeps, so two concurrent requests to one host never start together. `probe.py` keeps using `wait` and `mark`.
- Only HTTP 200 is success (and 304 when `conditional`). 202 and other 2xx are `unexpected_status`: that is how the bot walls answered in step 0.
- `max_bytes` counts **decoded** bytes read from `aiter_bytes()`, over the final response of a redirect chain; the read stops at the cap. This closes step 0's decision 22.
- Retries: 429, 500, 502, 503, 504, connection errors and timeouts; waits 2 s, 8 s, 30 s through the injected `sleep`. `Retry-After` is honoured up to 120 s; a longer one raises `BudgetExhaustedError`. Other 4xx are not retried. A usable answer is always returned. When it carries GitHub's `x-ratelimit-remaining: 0`, that host's budget is closed until `x-ratelimit-reset`, and the next request to it raises `BudgetExhaustedError`.
- `conditional=True` sends `If-None-Match` and `If-Modified-Since` from `http_cache`. The fetcher only reads that table. The answer's validators come back in `FetchResult.validators`, and `store_page` writes them in the transaction that stores the page (Task 7). Saved any earlier, a crash between the answer and the store would turn the next request into a 304, and those records would never arrive.
- With `github_token` given, requests to `api.github.com` carry it and that host's budget is 4,000 an hour. The fetcher adds nothing else to any request.

- [ ] **Step 1: Write the failing tests** (`httpx.MockTransport`; fake clock and sleep, so no test waits).

```python
async def test_user_agent_is_tnl(): ...
async def test_200_returns_body_and_headers(): ...
async def test_202_is_unexpected_status(): ...
async def test_403_is_not_retried(): ...                       # handler called once
async def test_503_then_200_retries_and_succeeds(): ...        # sleeps == [2]
async def test_four_503s_raise_after_three_retries(): ...      # four calls, sleeps == [2, 8, 30]
async def test_retry_after_longer_than_120s_raises_budget(): ...
async def test_decoded_body_over_cap_raises_too_large():       # 1 KB of gzip that expands to 5 MB, max_bytes=100_000
    ...                                                        # and fewer than 300_000 decoded bytes were read
async def test_cap_applies_after_a_redirect(): ...
async def test_redirect_loop_is_reported(): ...
async def test_conditional_get_sends_etag_and_returns_not_modified(db): ...
async def test_fetcher_never_writes_http_cache(db): ...
async def test_same_host_requests_are_spaced(): ...            # fake clock: second request waits 3.0 s
async def test_concurrent_requests_to_one_host_do_not_start_together(): ...
async def test_strict_client_raises_on_202(): ...
async def test_hourly_budget_raises_instead_of_sleeping(): ... # policy budget 2 -> third call BudgetExhaustedError
async def test_rate_limit_zero_returns_this_answer_and_blocks_the_next(): ...
async def test_github_token_goes_to_api_github_com_only(): ... # a request to any other host carries no Authorization header
def test_probe_still_exports_host_throttle(): from tnl.probe import HostThrottle, USER_AGENT
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify** → pass, clean; step 0's `tests/test_probe.py` still passes unchanged.
- [ ] **Step 5: Commit.** `git commit -m "Add the shared polite fetcher"`

---

## Phase B — Intake

### Task 6: Identifiers

**Files:**
- Create: `server/src/tnl/ids.py`, `server/tests/test_ids.py`

**Interfaces:**
- Produces:

```python
SCHEMES = ("arxiv", "doi", "github", "url", "hn", "ietf", "nsf_award", "nih_appl", "se", "gh_issue", "gh_release", "fr", "cpsc")
def normalize_id(scheme: str, value: str) -> str | None        # None when the value is not a valid id of that scheme
def canonical_url(url: str) -> str | None
def ids_from_url(url: str) -> list[tuple[str, str]]            # specific ids first, then ("url", canonical_url)
def ids_from_text(text: str) -> list[tuple[str, str]]          # arXiv ids, DOIs and github.com/owner/repo found in prose
def parse_reference(text: str) -> list[tuple[str, str]]        # what a person pastes into "Why not?"
def expand_ids(ids: Iterable[tuple[str, str]]) -> list[tuple[str, str]]   # adds aliases: a 10.48550/arxiv.<id> DOI also gives ("arxiv", <id>)
```

Rules: `arxiv` has no version suffix and keeps old-style ids (`hep-th/9901001`). `doi` is lower case; `10.48550/arxiv.<id>` also yields the `arxiv` id. `github` is `owner/repo` in lower case, without `.git`, a trailing slash or a path. `canonical_url` lower-cases scheme and host, drops the fragment, default ports, a trailing slash and the query keys `utm_*`, `ref`, `fbclid`, `gclid`; it returns `None` for anything that is not `http` or `https`. `ietf` is the draft name without its `-NN` revision. `gh_issue` (`owner/repo#n`) and `gh_release` (`owner/repo@tag`) lower-case the repository part. Every other scheme is the trimmed value. `ids_from_url` knows the page URL of every scheme a step 1 source produces: arXiv `abs` and `pdf`, `doi.org`, bioRxiv and medRxiv content URLs (the DOI without its `v<N>` suffix), Hugging Face `papers/<arxiv id>`, GitHub repository, issue and release URLs, Stack Exchange question URLs, Hacker News `item?id=`, IETF datatracker `doc/<name>` and Federal Register document URLs. A stored item must be findable by the address a person copies from the browser.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("raw", [
    "2611.01234", "arXiv:2611.01234v2", "https://arxiv.org/abs/2611.01234", "http://arxiv.org/pdf/2611.01234v3.pdf",
    "https://doi.org/10.48550/arXiv.2611.01234", "10.48550/ARXIV.2611.01234",
])
def test_every_arxiv_form_gives_one_id(raw): assert ("arxiv", "2611.01234") in parse_reference(raw)

@pytest.mark.parametrize("raw", [
    "https://github.com/Espressif/esp-idf", "github.com/espressif/esp-idf.git",
    "https://github.com/espressif/esp-idf/tree/master/components", "git@github.com:espressif/esp-idf.git",
])
def test_every_github_form_gives_one_id(raw): assert ("github", "espressif/esp-idf") in parse_reference(raw)

@pytest.mark.parametrize("url, expected", [
    ("https://www.biorxiv.org/content/10.1101/2026.11.20.123456v2", ("doi", "10.1101/2026.11.20.123456")),
    ("https://huggingface.co/papers/2611.01234", ("arxiv", "2611.01234")),
    ("https://github.com/zephyrproject-rtos/zephyr/issues/123", ("gh_issue", "zephyrproject-rtos/zephyr#123")),
    ("https://github.com/espressif/esp-idf/releases/tag/v6.0", ("gh_release", "espressif/esp-idf@v6.0")),
    ("https://electronics.stackexchange.com/questions/123456/some-title", ("se", "electronics:123456")),
    ("https://news.ycombinator.com/item?id=42", ("hn", "42")),
    ("https://datatracker.ietf.org/doc/draft-ietf-core-coap-09/", ("ietf", "draft-ietf-core-coap")),
    ("https://www.federalregister.gov/documents/2026/11/30/2026-12345/some-rule", ("fr", "2026-12345")),
])
def test_page_urls_of_stored_items_parse_to_their_id(url, expected): assert expected in ids_from_url(url)

def test_doi_is_lower_cased_and_unwrapped(): ...            # "DOI: 10.1101/2026.11.20.123456" -> ("doi", "10.1101/2026.11.20.123456")
def test_old_style_arxiv_id(): ...                          # "hep-th/9901001v2" -> ("arxiv", "hep-th/9901001")
def test_canonical_url_drops_tracking_and_fragment(): ...
def test_ids_from_text_finds_ids_inside_an_abstract(): ...  # "Code: https://github.com/a/b. See arXiv:2501.00001."
def test_version_number_is_not_mistaken_for_an_arxiv_id(): assert ids_from_text("firmware 2024.10345 build") == []
def test_arxiv_doi_expands_to_both_ids(): assert ("arxiv", "2611.01234") in expand_ids([("doi", "10.48550/arxiv.2611.01234")])
def test_garbage_gives_nothing(): assert parse_reference("   ") == [] and normalize_id("doi", "not a doi") is None
def test_non_http_url_is_rejected(): assert canonical_url("javascript:alert(1)") is None
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean.
- [ ] **Step 5: Commit.** `git commit -m "Add identifier normalisation and extraction"`

---

### Task 7: Registry, connector contract and the ingest pipeline

**Files:**
- Create: `server/src/tnl/ingest.py`, `server/src/tnl/registry.py`, `server/src/tnl/intake.py`, `server/src/tnl/connectors/__init__.py`, `server/src/tnl/connectors/base.py`, `server/src/tnl/connectors/selftest.py`, `server/src/tnl/data/sources.toml`, `server/tests/test_ingest.py`, `server/tests/test_registry.py`, `server/tests/test_intake.py`, `server/tests/test_ingest_restart.py`, `server/tests/connectors/__init__.py`, `server/tests/connectors/fixtures/README.md`
- Modify: `server/src/tnl/runtime.py` (handler `source.fetch`; registry sync in `build_runtime`; source schedules in `all_schedules`; orphaned runs in `Runtime.recover`), `server/src/tnl/cli.py` (`COMMAND_MODULES` gains `tnl.intake`)

**Interfaces:**
- Consumes: Tasks 1 to 6.
- Produces:

```python
# tnl.ingest
@dataclass(frozen=True)
class Obs: kind: str; value_num: float | None = None; value: Any = None; observed_at: datetime | None = None
           only_on_change: bool = False
@dataclass(frozen=True)
class Evidence: quote: str; author_key: str | None = None; kind: str = "statement"
@dataclass(frozen=True)
class RawRecord:
    external_id: str; kind: str; url: str; title: str
    body: str = ""; authors: tuple[str, ...] = (); published_at: datetime | None = None
    ids: tuple[tuple[str, str], ...] = ()               # identities of this work
    links: tuple[tuple[str, str, str], ...] = ()        # (rel, scheme, value) to other works
    observations: tuple[Obs, ...] = ()
    version: str | None = None
    evidence: Evidence | None = None                    # problem-side records
    raw: Mapping[str, Any] | None = None
@dataclass(frozen=True)
class Rejected: reason: str; raw: Mapping[str, Any]     # a row that could not become a record
@dataclass(frozen=True)
class Page:
    records: Sequence[RawRecord] = ()
    rejected: Sequence[Rejected] = ()
    cursor: Mapping[str, Any] | None = None             # None: unchanged. Otherwise the WHOLE new cursor
    resume: Mapping[str, Any] | None = None             # where the run goes on after this page; None on the run's last page
    available: int | None = None; warnings: tuple[str, ...] = ()
    validators: tuple[tuple[str, str | None, str | None], ...] = ()     # (url, ETag, Last-Modified) to save with this page
@dataclass(frozen=True)
class StoreResult: new: int; seen_again: int; versions: int; rejected: int; item_ids: tuple[int, ...]
def store_page(s, source: Source, page: Page, *, now: datetime,
               job_id: int | None = None, run_id: int | None = None) -> StoreResult
def store_rejected_only(s, source: Source, page: Page, *, now: datetime, run_id: int | None = None) -> int
def replay_rejected(s, source: Source, to_record: Callable[[Mapping[str, Any]], RawRecord], *, now: datetime) -> StoreResult

# tnl.connectors.base   (re-exports Page, Rejected, RawRecord)
class SourceError(Exception): ...          # the source answered, but not usably
def convert_rows(rows: Iterable[Mapping[str, Any]],
                 to_record: Callable[[Mapping[str, Any]], RawRecord]) -> tuple[list[RawRecord], list[Rejected]]
class Connector(Protocol):
    name: str
    snapshot: bool                         # True: no cursor; a poll that was missed cannot be made up
    def to_record(self, raw: Mapping[str, Any]) -> RawRecord
    def pages(self, *, config: Mapping[str, Any], cursor: Mapping[str, Any] | None,
              resume: Mapping[str, Any] | None, fetcher: Fetcher, now: datetime,
              settings: Settings) -> AsyncIterator[Page]: ...
CONNECTORS: dict[str, Connector]
def register(connector: Connector) -> None

# tnl.registry
@dataclass(frozen=True)
class SourceEntry:
    key: str; name: str; role: str; connector: str; interval_s: int; config: dict[str, Any]
    needs: str | None = None; blocked: str | None = None; planned: str | None = None
    trial: bool = False; note: str = ""
    hosts: tuple[str, ...] = ()                         # page hosts of this source, for "Why not?"
def load_registry(path: Path | None = None) -> list[SourceEntry]       # packaged sources.toml (Task 10 adds outlets.txt)
def sync_registry(s, entries: Sequence[SourceEntry], settings: Settings, *, now: datetime) -> None
def is_runnable(source: Source) -> bool                 # state is active or trial

# tnl.intake
async def run_source(db: Database, fetcher: Fetcher, settings: Settings, source_key: str, *,
                     job: Job | None = None, ctl: JobControl | None = None,
                     clock: Callable[[], datetime] = utcnow, max_pages: int = 50) -> SourceRun
def make_handlers(db: Database, fetcher: Fetcher, settings: Settings) -> dict[str, Handler]
                                                        # {"source.fetch": ...}; job payload {"source_key": str}
def source_schedules(s) -> list[ScheduleSpec]           # key "source:<key>", kind "source.fetch", for runnable sources
def close_orphaned_runs(s, *, now: datetime) -> int     # rows still "running" -> failed, error "interrupted"
```

- CLI: `tnl sources sync`, `tnl sources list`, `tnl sources run KEY` (enqueues with the schedule's dedupe key `schedule:source:<key>`; a running server does the work), `tnl sources run KEY --inline` (runs in this process under the instance lock, for use while no server runs), `tnl sources replay-rejected KEY`.

A source keeps two positions, and the difference between them is what prevents silent loss:
- **`cursor`: what has been read completely.** It moves only when a window, or one partition's window, has been read to its end.
- **`resume`: where an unfinished run goes on.** It is saved with every page and cleared by the run's last page. A run that stops for any reason (a kill, a page cap, a request budget, an error on page k) continues from `resume`; it never starts its window again and can never be stuck behind a cap.

**Paging rules for every connector** (the task reviewer of every connector checks these one by one):
- **P1.** A page's `cursor` covers only what is completely read. It is always the whole cursor, with the entries of other partitions (repositories, sites, groups) copied unchanged.
- **P2.** Every page except the run's last carries `resume`. `resume` holds everything needed to go on: the partition, the window's bounds, the position.
- **P3.** A `resume` that does not fit the current config (a partition that is gone) is ignored and the run starts from the cursor.
- **P4.** For a source read by date, the window ends today and the cursor never passes yesterday. So every day is read once more after it has closed, and paging by offset inside a day that is still filling can only repeat records, not lose them for good.
- **P5.** A listing read newest first may page by offset or by "next" links: new entries push old ones down, which repeats them and skips none. A listing read oldest first, with no end bound, pages by key: the next request starts at the last record's sort value, inclusive.
- **P6.** Boundaries are inclusive (`>=` the cursor). A record seen again costs nothing.
- **P7.** A connector yields the page it holds before it raises an error or a deferral for the next request.
- **P8.** In a partitioned source one partition's failure becomes a page warning; that partition's cursor entry and validators stay as they were. `BudgetExhaustedError` is never turned into a warning.
- **P9.** A parser that does not find the list it expects (a renamed container field) raises `SourceError`; it never returns an empty list. A single row that cannot be converted becomes a `Rejected` with the whole row, through `convert_rows`; the other rows of the page are kept.

**`store_page` rules** (one transaction, the caller's):
1. Clean each record: NFC, whitespace collapsed in the title, trimmed in the body. Every id and link value goes through `normalize_id` and the ids through `expand_ids`; an invalid one is left out and named in a trace row `ingest / invalid_id`. `("url", canonical_url(record.url))` is added to the ids. A record with an empty title or `external_id` becomes a `Rejected`.
2. Every `Rejected`, from the page or from rule 1, is stored whole in `rejected_records` with its reason, and counted.
3. Find the item: by (`source`, `external_id`) in `item_sources`; else by any of the record's ids in `item_ids`; else create it. If these point at two different items: use the one with the lower id, write a trace row `ingest / id_conflict` on both, merge nothing.
4. New item: the `items` row (`content_hash` = SHA-256 of title, a newline and body), its `item_sources` row (external id, raw record, `last_hash`), every id, the trace row `ingest / stored` with source key and external id. The FTS trigger indexes it.
5. Known item, first time from this source: its own `item_sources` row (external id, raw record, `last_hash`) and a trace row `ingest / seen_again`. New ids are added with `ingest / linked`.
6. Versions are kept per source. When a source's record hash differs from that source's `last_hash`, or a source's first record differs from the item's `content_hash`: an observation `version` holding the version label, the source, the hash, title and body; a trace row `ingest / version`; `last_hash` updated; and `items.latest_text` set to that title and body, which the FTS index reads. The same hash again writes nothing. **The item's own title and body never change.**
7. Links are upserted. Any link whose (`dst_scheme`, `dst_value`) now matches an `item_ids` row gets `dst_item_id`, including links stored earlier.
8. Observations are inserted; a record's `observed_at` defaults to `now`. One marked `only_on_change` is skipped when the item's latest observation of that kind from this source has the same `value_num` and the same `value`.
9. A new item with `evidence`: one `demand_evidence` row with the quote word for word, its SHA-256, the URL, the URL's host as `domain`, `author_key`, `observed_at` = `published_at` or `now`, `entered_by = "system"`.
10. `source.resume = page.resume` (so `None` clears it); `source.cursor = page.cursor` when it is not `None`; the page's `validators` are written to `http_cache`. One `items.stored` event with the source key, the count and at most 20 new item ids.

`store_rejected_only` writes rule 2 and nothing else: no cursor, no resume, no validators. `replay_rejected` runs every unresolved rejected row of a source through the connector's current `to_record`; rows that now convert are stored by the rules above and get `resolved_at`.

**`run_source` rules:**
1. A source that is not runnable gets a run row with outcome `failed` and the error `not runnable: <state>`; nothing is called.
2. Open a `source_runs` row (`window_from` = the old cursor as text, `window_to` = now), emit `source.run.started`, and call `pages(cursor=source.cursor, resume=source.resume, …)`.
3. Each page is stored in its own transaction by `store_page`: records, rejected rows, cursor, resume and validators together or not at all.
4. A page that has rows, all of them rejected (`rows > 0` and every one rejected): `store_rejected_only` in its own transaction, then `SourceError`. An empty page is not this case.
5. After a page is stored the source's state is read again. If the owner paused it, the run closes as `partial` with the error `paused` and the job ends normally.
6. Exceptions, in this order. `BudgetExhaustedError`: the run closes as `partial` and `RetryLater(retry_in_s, …)` is raised. **Any** other exception: the run closes as `failed`, `last_error` is set, `consecutive_failures` rises, and the exception is raised again so that the queue retries with backoff. A parser's `KeyError` is a failed run like a `SourceError`; no run is left `running`.
7. The page cap. After `max_pages` stored pages (the source's config value, else the default) the connector is asked for one more page. If there is none, the run is complete. If there is one and the cursor or the resume moved during the run: the run closes as `partial` and `RetryLater(0, …)` is raised, so the same job goes on at once. If neither moved: the run closes as `failed` and `SourceError` is raised with an error that names the cap.
8. Outcome of a run that ends by itself: `partial` when any page had a warning or a rejected row (the warnings are joined into `error`), else `ok`. `ok` and `partial` reset `consecutive_failures` and set `last_success_at`.
9. Every close emits `source.run.finished`. `Runtime.recover()` calls `close_orphaned_runs`.
10. `tnl sources run KEY --inline` calls `run_source` in a loop: a `RetryLater` of 5 seconds or less runs it again; a longer one prints when the source may be tried again and exits 0; a failure exits 1.

**`sync_registry` rules:** upsert by key. The file wins for name, role, connector, config, interval, note and hosts. `owner_state` (paused or retired, set only by the owner) is never changed by a sync. The effective `state`, first match wins: `blocked` set → `blocked`; `needs = "key:<settings field>"` and that field empty → `needs_key`; `needs = "contact"` and no `contact_email` → `needs_contact`; `planned` set, or a connector name that is not registered → `planned`; `owner_state` set → that; otherwise `trial` or `active`. `state_reason` is set for every state that is not runnable (the blocked or planned text, `connector not built`, the missing key's name, `no contact address`, `paused by the owner`) and cleared when the source becomes runnable. Neither `cursor` nor `resume` is touched. A key that disappears from the file gets the state `retired` with `state_reason = "removed from the registry file"` (its items stay) and comes back when the key returns.

**`sources.toml`** holds every source of the spec's two lists, including the ones not built. Per entry: `key`, `name`, `role`, `connector`, `interval_hours`, `hosts`, optional `needs`, `blocked`, `planned`, `trial`, `note`, and a `[source.config]` table. Every row has at least one host, the blocked and planned ones too (`openreview`: `openreview.net`). Its 40 keys:
- To be built in this plan (13; their connector tasks fill in the config): `arxiv`, `hf_daily_papers`, `biorxiv`, `medrxiv`, `github_releases`, `ietf_drafts`, `nsf_awards`, `nih_reporter`, `github_issues`, `stackexchange`, `federal_register`, `cpsc_recalls`, `hackernews`. Until its connector is registered each shows as `planned`.
- `blocked` (6), with the step 0 finding as text: `openreview` ("HTTP 403 without a token"), `sbir_awards` and `sbir_solicitations` ("HTTP 403"), `fcc_eas` ("HTTP 403, bot wall"), `dblp` and `eur_lex` ("HTTP 202, bot wall").
- `planned` (14), with the reason as text: `fda_maude` ("needs a choice of device areas"), `eu_funding` ("request shape unverified, 0 records"), `arxiv_oai`, `openalex`, `crossref`, `semantic_scholar`, `pypi`, `crates_io`, `gharchive`, `zenodo`, `openfda_510k` ("arrives with the step that reads it"); `nasa_t2`, `clinicaltrials`, `grants_gov` ("answered or listed in step 0; not in the design's source lists").
- `needs = "key:<field>"` (5): `sam_gov` (`sam_key`), `regulations_gov` (`regulations_key`), `uspto_odp` (`uspto_key`), `epo_ops` (`epo_key`), `nexar` (`nexar_key`). `needs = "contact"` (2): `crossref_polite`, `sec_edgar`.

**Connector `selftest`** (for tests only; `load_registry` adds its row when the environment has `TNL_SELFTEST=1`): config `{"pages": int, "per_page": int, "sleep_s": float}`. Record n has the external id `st-<n>` and the arXiv id `9901.<n as 5 digits>`, given as a bare id on even n and as an `abs` URL on odd n. Page k carries `resume = {"page": k + 1}`; the last page carries `cursor = {"done": true}`.

- [ ] **Step 1: Write the failing tests.**

```python
# test_ingest.py
def test_new_record_creates_item_source_row_ids_trace_and_fts_row(db): ...
def test_same_record_twice_is_one_item(db): ...                     # second call: new == 0, seen_again == 0, one items row
def test_second_source_same_arxiv_id_is_one_item(db):               # arXiv stores ("arxiv","2611.01234"); another source sends
    ...                                                             # ids=(("arxiv","2611.01234"),) -> 1 item, 2 item_sources rows,
                                                                    # a seen_again trace naming the second source
def test_second_source_is_found_again_by_its_own_external_id(db):   # joined by DOI first; later the same external_id with a
    ...                                                             # new URL and no DOI -> still the same item
def test_ids_are_normalised_and_expanded_before_lookup(db):         # an upper-case DOI, and a 10.48550/arxiv DOI alone,
    ...                                                             # each meet the item stored under the arXiv id
def test_invalid_id_is_dropped_with_a_trace_row(db): ...
def test_every_item_gets_a_url_id(db): ...
def test_changed_text_is_a_version_not_an_overwrite(db):            # items.title unchanged; one "version" observation;
    ...                                                             # items.latest_text holds the new text
def test_same_version_replayed_writes_nothing(db): ...
def test_reverting_to_the_first_text_is_a_version_too(db): ...
def test_version_from_a_second_source_is_recorded(db): ...
def test_id_conflict_is_traced_and_nothing_is_merged(db): ...
def test_dangling_link_resolves_when_its_target_arrives(db): ...
def test_empty_title_is_rejected_kept_whole_and_the_page_continues(db): ...    # rejected == 1, new == 1, one rejected_records row
def test_replay_stores_a_rejected_row_once_the_parser_can_read_it(db): ...
def test_only_on_change_compares_number_and_value(db): ...
def test_cursor_resume_validators_and_items_commit_together(db):    # an exception after store_page inside the same write block
    ...                                                             # -> none of the four exists afterwards
def test_cursor_none_leaves_the_cursor_and_resume_none_clears_resume(db): ...
def test_new_cursor_replaces_the_whole_cursor(db): ...
def test_evidence_row_keeps_the_quote_word_for_word(db): ...        # author_key, domain, observed_at, content_hash all set
def test_raw_record_round_trips_per_source(db): ...

# test_registry.py
def test_packaged_registry_loads_with_unique_keys(): ...
def test_every_spec_source_has_a_row_and_a_host(): ...              # the 40 keys listed above
def test_unregistered_connector_is_planned_not_scheduled(db): ...
def test_needs_key_without_key_is_not_scheduled(db): ...
def test_needs_key_wins_over_planned(db): ...                       # sam_gov has no connector and no key -> needs_key
def test_every_non_runnable_state_has_a_reason(db): ...
def test_blocked_source_keeps_its_reason(db): ...
def test_owner_pause_survives_a_key_being_removed_and_restored(db): ...
def test_removed_key_is_retired_and_returns_with_the_key(db): ...
def test_sync_never_touches_cursor_or_resume(db): ...
def test_schedules_cover_only_runnable_sources(db): ...
def test_source_schedules_are_part_of_all_schedules(tmp_path): ...  # events.prune and the source keys are enabled together

# test_intake.py  (a fake connector registered in the test)
async def test_run_stores_each_page_with_its_cursor_resume_and_validators(db): ...
async def test_source_error_fails_run_and_keeps_cursor(db):         # page 1 ok, page 2 raises SourceError -> outcome failed,
    ...                                                             # cursor unchanged, resume == page 1's, consecutive_failures == 1
async def test_next_run_continues_from_resume(db):                  # after that failure the connector is called with page 1's resume
async def test_window_longer_than_the_page_cap_finishes_over_several_runs(db):
    ...                                                             # 120 pages, cap 50, cursor only on the last page ->
                                                                    # RetryLater(0) twice, then ok; every record stored once
async def test_page_cap_without_any_movement_is_a_failed_run(db): ...   # SourceError; the error names the cap
async def test_exactly_cap_pages_is_a_complete_run(db): ...
async def test_zero_records_with_no_error_is_ok_and_says_zero(db): ...
async def test_budget_exhausted_is_partial_and_deferred_after_storing_the_page_in_hand(db): ...
async def test_unexpected_exception_closes_the_run_as_failed(db): ...   # the connector raises KeyError
async def test_all_rows_rejected_keeps_them_fails_the_run_and_moves_nothing(db): ...
async def test_some_rows_rejected_is_a_partial_run(db): ...
async def test_owner_pause_stops_the_run_at_the_next_page(db): ...
async def test_run_on_a_blocked_source_calls_nothing(db): ...       # the fake connector fails the test if called
async def test_five_failures_do_not_disable_the_source(db): ...     # state still "active"
async def test_run_emits_started_and_finished_events(db): ...
def test_orphaned_running_rows_are_closed_by_recover(tmp_path): ...
def test_convert_rows_rejects_one_bad_row_and_keeps_the_rest(): ...

# test_ingest_restart.py  (real processes, real kill; TNL_SELFTEST=1; 30 pages of 20 records, 0.1 s a page)
def test_kill_during_ingest_stores_each_identity_once(tmp_path):
    # start `tnl sources run selftest --inline` as in Task 4's restart test; kill it once 5 to 20 pages are stored
    # start it again and wait for exit 0
    # then: exactly 600 items; exactly one item for each arXiv id 9901.00000 … 9901.00599;
    #       the first source_runs row is failed "interrupted", the second ok; resume is null; cursor == {"done": true}
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean. `uv run tnl sources sync && uv run tnl sources list` prints every row with its state and reason.
- [ ] **Step 5: Commit.** `git commit -m "Add the source registry, the connector contract and the ingest pipeline"`

---

### Connector tasks 8 to 14: the pattern

Each connector module has `to_record(raw)` for one row, a pure `parse(payload) -> tuple[list[RawRecord], list[Rejected]]` that finds the rows and passes them through `convert_rows`, and a `pages(...)` that builds requests, cursors and resume positions. Each task has the same steps:

- [ ] **Capture.** The real requests the task names, at most three per source, each with `uv run tnl fetch "<url>" --out tests/connectors/fixtures/<name>`. Trim each file by hand to at most 3 records and 30 KB, keeping its structure. Add a line to `tests/connectors/fixtures/README.md`: URL, date, what was trimmed. **If a field name in the capture differs from this plan, the capture wins**; note the difference in the README. If a request fails: record the answer and its date in the registry row's `planned` text, skip the connector and report it. A row becomes `blocked` only for a wall as in step 0 (403, or 202 with no data) seen on two different days.
- [ ] **Write the failing tests:** `test_parse_fixture` (the mapped fields of the first record, checked value by value), `test_missing_envelope_raises_source_error`, `test_bad_row_is_rejected_and_the_rest_are_kept`, `test_resume_continues_where_the_last_page_stopped` (for every connector that pages), the request, cursor and resume tests named in the task, and a new case in `tests/connectors/test_privacy.py` (created in Task 8): the connector runs against a mock transport with `contact_email` and every key set to marker strings; no request contains the contact marker, and a key marker appears only on its own host.
- [ ] **Run → FAIL. Implement. Run → pass**, lint and types clean.
- [ ] **One live run**, with no server running: `uv run tnl sources run <key> --inline`; `uv run tnl sources list` shows the counts. Write them into the commit body.
- [ ] **Commit.**

Common rules: the task imports its module in `connectors/__init__.py` so that it registers, and fills its row's `[source.config]` in `sources.toml`; `kind`, ids and links as the task's table says; every record has the public address of its page as `url`; `links` always include `("mentions", scheme, value)` for every id that `ids_from_text` finds in the title and body; `raw` is the source record. A first run with no cursor looks back `first_lookback_days` (config, default 7). The paging rules P1 to P9 of Task 7 hold for every connector; each task below says only how they apply.

---

### Task 8: arXiv

**Files:** Create `server/src/tnl/connectors/arxiv.py`, `server/tests/connectors/test_arxiv.py`, `server/tests/connectors/test_privacy.py`, fixtures `arxiv_page.atom`, `arxiv_empty_page.atom`. Modify `server/pyproject.toml` (add `feedparser>=6.0.11`; mypy `ignore_missing_imports` for `feedparser.*`).

**Request:** `GET http://export.arxiv.org/api/query?search_query=cat:A+OR+cat:B…&sortBy=submittedDate&sortOrder=descending&start=N&max_results=200`. Categories come from the config as named groups of at most 12 (`[source.config.groups]`, for example `cs_1`, `eess`, `physics`), one group after another. `start` rises by the number of entries the page held. Parsed with feedparser.

**Config (proposal):** every `cs.*` and `eess.*` category listed by name, plus `physics.app-ph`, `physics.ins-det`, `physics.optics`, `cond-mat.mtrl-sci`, `cond-mat.mes-hall`, `quant-ph`, `stat.ML`. `interval_hours = 12` (arXiv announces once a day).

| Field | From |
|---|---|
| `external_id`, id `arxiv` | the entry id without the version |
| `version` | `v<N>` from the entry id |
| `kind` | `preprint` |
| `url` | `https://arxiv.org/abs/<id>` |
| `title`, `body`, `authors` | `title`, `summary`, `authors[].name` |
| `published_at` | `published` (the first version's date) |
| id `doi` | `arxiv_doi` when present |
| observation `categories` | primary category and all tags |

**Paging** (newest first, so P5 allows offsets). The partition is the group. Cursor: `{"groups": {<group name>: <ISO time of the newest "published" stored for that group>}}`. Resume: `{"group": <name>, "start": <N>, "newest": <newest "published" seen in this group so far>}`. A group ends when a page's oldest entry is more than **5 days** older than the group's cursor, or `start` reaches `totalResults`; its last page carries the whole cursor with that group's entry set to `newest`, and a resume that names the next group. The 5 days are there because arXiv announces papers days after their submission date, so a strict cursor would lose the late ones. A paper announced more than 5 days after its submission date would still be missed: Task 24 checks that against arXiv's own announcement feed. Storing is idempotent, so the overlap costs only requests: roughly 50 pages a run at one request every 3 seconds (an estimate; Task 24 measures it).

**Task tests:**

```python
def test_parse_fixture(): ...
def test_a_group_of_more_than_twelve_categories_is_a_config_error(): ...
async def test_first_run_looks_back_seven_days(): ...
async def test_paging_stops_five_days_past_the_group_cursor(): ...
async def test_run_after_gap_pages_back_to_cursor():          # cursor 9 days old -> pages are requested until entries
    ...                                                       # are older than cursor - 5 days; the group's entry ends at the newest
async def test_empty_page_while_total_says_more_raises_source_error(): ...   # fixture arxiv_empty_page.atom
async def test_each_group_writes_the_whole_cursor_on_its_last_page(): ...    # the other groups' entries are still in it
async def test_every_page_but_the_last_carries_resume(): ...
async def test_resume_continues_in_the_same_group_at_the_same_start(): ...
async def test_failure_in_the_second_group_keeps_the_first_groups_cursor(): ...
async def test_short_page_continues_from_start_plus_its_count(): ...
def test_replaced_version_keeps_the_same_external_id(): ...   # v2 entry -> same external_id, version "v2"
```

Commit: `git commit -m "Add the arXiv connector"`

---

### Task 9: Hugging Face daily papers, bioRxiv and medRxiv

**Files:** Create `connectors/hf_papers.py`, `connectors/biorxiv.py`, tests `test_hf_papers.py`, `test_biorxiv.py`, fixtures `hf_daily.json`, `hf_daily_undated.json`, `biorxiv_page.json`, `biorxiv_error.json`, `biorxiv_empty_day.json`.

**Hugging Face.** `GET https://huggingface.co/api/daily_papers?date=YYYY-MM-DD`. The `date` parameter was not probed: the capture requests yesterday's date and the undated listing and checks that the two differ. Fields: `paper.id` → `external_id` and id `arxiv`; `url` = `https://huggingface.co/papers/<id>`; `paper.title`, `paper.summary`; `publishedAt`; observation `upvotes` from `paper.upvotes` with `only_on_change`. `kind = "preprint"`. `interval_hours = 6`. This source failed once in two probe runs; the fetcher's retries cover that.
- *Dated mode:* one page per date, oldest first, from the cursor's date minus **3 days** to today (a listing still receives papers after its day). Each page carries the cursor `{"date": <that date, at most yesterday>}` and a resume naming the next date.
- *Snapshot mode*, if the capture shows that `date` is ignored: the undated listing only, no cursor, `snapshot = True`, and the registry note says "snapshot source, no backfill".

**bioRxiv and medRxiv.** One connector, two registry rows (`server = "biorxiv"` or `"medrxiv"`). `GET https://api.biorxiv.org/details/{server}/{from}/{to}/{offset}` with **both dates as `YYYY-MM-DD`**: the short interval form answers HTTP 200 with an error text (step 0). The offset rises by the page's record count until `messages[0].total` is reached. Fields: `doi` → `external_id` and id `doi`; `url` = `https://www.biorxiv.org/content/<doi>v<version>` (the server's host); `version`; `title`, `abstract`, `authors` (split on `;`), `date` → `published_at`; observation `category`; a `published` value other than `NA` → link `("published_as", "doi", value)`. `kind = "preprint"`. `interval_hours = 12`. Paging by P4: the window is the cursor's day to today; every page but the last carries the resume `{"from", "to", "offset"}`; the last page carries the cursor `{"date": <yesterday>}`.

**Task tests:**

```python
def test_parse_hf_fixture(): ...
async def test_hf_rereads_three_days_before_its_cursor(): ...
async def test_hf_cursor_never_passes_yesterday(): ...
async def test_hf_snapshot_mode_has_no_cursor(): ...
def test_parse_biorxiv_fixture(): ...
async def test_biorxiv_always_sends_two_full_dates(): ...                 # the request path matches /\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}/\d+$
async def test_biorxiv_error_text_with_http_200_raises_source_error(): ...  # fixture biorxiv_error.json
async def test_biorxiv_empty_day_is_ok_with_zero_records(): ...           # fixture biorxiv_empty_day.json: the capture
                                                                          # requests one past Sunday to record that wording
async def test_biorxiv_pages_until_total(): ...
async def test_biorxiv_cursor_is_only_on_the_last_page_and_is_yesterday(): ...
async def test_biorxiv_resume_continues_the_same_window_at_its_offset(): ...
def test_published_doi_becomes_a_link(): ...
```

Commit: `git commit -m "Add the Hugging Face daily papers and bioRxiv connectors"`

---

### Task 10: Ported scrapers, the seed parser and the attention panel

**Files:**
- Create: `server/src/tnl/scrapers/__init__.py`, `base.py`, `extraction.py`, `rss_scraper.py`, `html_scraper.py`, `seed.py` (from `Backend/app/scrapers/*` and `Backend/app/core/seed.py`, the database part of `seed.py` left out); `server/src/tnl/connectors/scraper.py`; `server/src/tnl/data/outlets.txt`; `server/tests/scrapers/__init__.py`, `conftest.py`, `test_extraction.py`, `test_rss_scraper.py`, `test_html_scraper.py`, `test_scraper_registry.py`, `test_seed.py`, `fixtures/*` (the ten files of `Backend/tests/fixtures/` and a copy of `Backend/thenewlayer_sources.txt` as `legacy_sources.txt`); `server/tests/connectors/test_scraper_connector.py`
- Modify: `server/pyproject.toml` (add `beautifulsoup4>=4.12`; mypy overrides for the three ported modules; `feedparser` came with Task 8), `server/src/tnl/registry.py` (`load_registry` also reads `outlets.txt`)

**Interfaces:**
- Produces: `tnl.scrapers.get_scraper(source, *, client: httpx.AsyncClient | None = None) -> BaseScraper`, `ScrapedArticle`, `tnl.scrapers.extraction` (its `html_to_text` is used by Task 13), `tnl.scrapers.seed.parse_seed_line`, `load_seed_sources(path: Path) -> list[dict[str, Any]]` (the path is required); connector `scraper`.

**Port rules:**
- Behaviour is not changed. Allowed edits, in the modules and in the tests: import paths, type annotations, and what `ruff format` and `ruff check --fix` rewrite. Measured on the 12 legacy files: 59 lint findings, 55 of them fixed automatically. The leftover `typing` imports are fixed by hand, and `B017` is ignored for `tests/scrapers/test_rss_scraper.py` and `tests/scrapers/test_html_scraper.py` in `pyproject.toml`, so those assertions stay as written.
- `BaseScraper.__init__(self, source, transport=None, client=None)`. With `client` the scraper uses it and does not close it; without, it builds its own as before, which is what the ported tests use.
- Both `DEFAULT_HEADERS` are replaced by `{"User-Agent": "tnl/0.1"}`: the old RSS header named the project and its repository.
- `get_scraper` raises `ValueError("playwright scraper is not part of this build")` for `playwright`.
- Test files change only at the top: imports (`app.scrapers` → `tnl.scrapers`, `tests.conftest` → `tests.scrapers.conftest`, `app.core.seed` → `tnl.scrapers.seed`); `conftest.py` loses its `sys.path` and environment lines, which served the old layout; `test_seed.py` defines `SEED_FILE = FIXTURES_DIR / "legacy_sources.txt"` and `load_seed_sources = functools.partial(seed.load_seed_sources, SEED_FILE)`. **No assertion changes its meaning**: below the top of each file only the formatter and the automatic fixes touch it. `test_playwright_method` skips itself, as it does today.
- mypy: `tnl.scrapers.extraction`, `rss_scraper` and `html_scraper` get `disallow_untyped_defs = false`, `disallow_untyped_calls = false`, `disallow_incomplete_defs = false`, `warn_return_any = false`. Cleaning their types is not this step's work.

**`outlets.txt`** uses the legacy pipe format and holds the attention panel (proposal, all `rss`, rows copied from the legacy file): Ars Technica, The Verge, TechCrunch, WIRED, The Register, MIT Technology Review, IEEE Spectrum, Hackaday, VentureBeat, Tom's Hardware, CNX Software, Quanta Magazine. `load_registry` turns each row into a `SourceEntry` with `role = "attention"`, `connector = "scraper"`, key `outlet_<slug>` (the name in lower case, other characters as `_`), and `fetch_full_content = false` in its config.

**Connector `scraper`:** builds a source object from the row's config, gets the scraper from `get_scraper(source, client=fetcher.strict_client)`, so requests are throttled, capped and refused unless they answer HTTP 200, and maps each `ScrapedArticle` to a `RawRecord`: `external_id` = canonical URL, `kind = "article"`, id `url`, title, `content` as body, author, `published_at`. A snapshot source: no cursor. A scraper's `ValueError` and any `httpx.HTTPError` become `SourceError`. A feed that yields no article at all is a `SourceError` as well: an outlet's feed is never honestly empty, and a bot wall can answer with an empty one. `snapshot = True`. Known limit, stated in the module: these requests are capped by raw size and do not get the fetcher's retries.

- [ ] **Step 1: Copy the tests and fixtures, fix the imports, run.** `uv run pytest tests/scrapers -v` → FAIL (package missing).
- [ ] **Step 2: Port the modules.** Run → **104 passed, 1 skipped** (50 + 21 + 14 + 5 + 14, and the Playwright registry test skipped).
- [ ] **Step 3: Write the failing tests for what is new** in `tests/connectors/test_scraper_connector.py` and `tests/test_registry.py`:

```python
def test_no_request_names_the_project():                   # every request of both scrapers has User-Agent "tnl/0.1"
async def test_scraper_uses_a_given_client_and_leaves_it_open(): ...
async def test_scraper_connector_maps_articles_to_records(): ... # fixture rss_full.xml -> 2 records, ids contain ("url", ...)
async def test_article_mentioning_an_arxiv_id_gets_a_link(): ...
async def test_scraper_errors_become_source_errors(): ...   # a malformed feed, HTTP 500, HTTP 202, a valid feed with no entries
def test_outlets_file_has_twelve_rss_rows_with_feed_urls(): ...
def test_outlet_sources_have_role_attention(): ...
```

- [ ] **Step 4: Implement, verify** → all pass, lint and types clean. One live run of `outlet_hackaday`.
- [ ] **Step 5: Commit.** `git commit -m "Port the legacy scrapers with their tests and add the attention panel"`

---

### Task 11: GitHub releases and issues

**Files:** Create `connectors/github.py` (two connectors, `github_releases` and `github_issues`), `tests/connectors/test_github.py`, fixtures `github_releases.json`, `github_issues.json`.

Both read a `repos` list from the config. The partition is the repository. Cursor: `{"repos": {"owner/repo": <ISO time>}}`. Resume: `{"repo": <name>, "next": <the "next" link, or null to start that repository>, "newest": <newest time seen in it so far>}`. **One `Page` per HTTP answer.** Listings are newest first, so P5 allows following the `Link: rel="next"` header. A repository ends when a whole page is older than its cursor, or there is no next link; that page carries the whole cursor with this repository's entry set to `newest`, and a resume naming the next repository. Entries at or after the cursor are yielded (P6). A repository that answers 404 or 410 becomes a page warning that names it (P8); the others continue. Anonymous use is 60 requests an hour for both sources together; the fetcher's budget is 50, and a run that meets it goes on from its resume when the budget opens. `interval_hours = 6`.

**Releases.** `GET https://api.github.com/repos/{repo}/releases?per_page=100`. The first request of a repository is sent with `conditional=True`, but only when no resume is pending for that repository; its validators go into the `Page`. A 304 ends that repository with no records. A 304 says only that the first page is unchanged: a new release always appears there, and an edit to a release further down is not seen. That limit is stated in the module. Drafts are skipped. `external_id` and id `gh_release` = `owner/repo@tag_name`; `kind = "release"`; `url` = `html_url`; `name` or `tag_name` as title; `body`; `published_at`; link `("release_of", "github", "owner/repo")`; observation `prerelease` when true.
Proposal: `espressif/esp-idf`, `zephyrproject-rtos/zephyr`, `raspberrypi/pico-sdk`, `nrfconnect/sdk-nrf`, `apache/nuttx`, `tensorflow/tflite-micro`, `ARM-software/CMSIS-NN`, `microsoft/onnxruntime`, `ggml-org/llama.cpp`, `apache/tvm`, `pytorch/executorch`, `micropython/micropython`, `RIOT-OS/RIOT`, `lvgl/lvgl`, `embassy-rs/embassy`.

**Issues.** `GET https://api.github.com/repos/{repo}/issues?state=all&sort=created&direction=desc&since=<cursor>&per_page=100`. Entries with a `pull_request` key are skipped. `external_id` and id `gh_issue` = `owner/repo#number`; `kind = "issue"`; `url` = `html_url`; `title`; `body` cut at 20,000 characters; `created_at` → `published_at`; observations `comments` and `reactions_plus_one` with `only_on_change`; link `("about", "github", "owner/repo")`; `evidence = Evidence(quote = title + two newlines + the first 1,000 characters of the body, author_key = "github:" + user.login)`. Role `problem`.
Proposal: `zephyrproject-rtos/zephyr`, `espressif/esp-idf`, `raspberrypi/pico-sdk`, `tensorflow/tflite-micro`, `pytorch/executorch`, `ggml-org/llama.cpp`, `micropython/micropython`, `apache/nuttx`, `embassy-rs/embassy`, `lvgl/lvgl`, `RIOT-OS/RIOT`, `microsoft/onnxruntime`.

**Task tests:**

```python
def test_parse_releases_fixture(): ...
def test_drafts_are_skipped(): ...
async def test_first_request_is_conditional_and_304_ends_the_repository(): ...
async def test_no_conditional_request_while_a_resume_is_pending(): ...
async def test_etag_is_saved_only_with_the_stored_page(db): ...    # the store fails -> the next request sends no If-None-Match
def test_parse_issues_fixture(): ...
def test_pull_requests_are_not_issues(): ...
def test_issue_evidence_quote_is_verbatim_and_has_an_author_key(): ...
async def test_issues_send_since_from_the_repo_cursor(): ...
async def test_next_link_is_followed_until_a_whole_page_is_older(): ...   # 250 new entries -> three requests, all yielded
async def test_entry_at_exactly_the_cursor_time_is_yielded(): ...
async def test_page_cursor_keeps_the_other_repositories(): ...
async def test_budget_stop_resumes_at_the_saved_next_link(): ...     # BudgetExhaustedError after page 2 -> the next run's
                                                                     # first request is page 3 of the same repository
async def test_missing_repo_is_a_warning_and_the_rest_continue(): ...   # 404 for one repo -> its cursor entry unchanged
async def test_rate_limit_zero_stores_this_page_then_defers(): ...
```

Commit: `git commit -m "Add GitHub release and issue connectors"`

---

### Task 12: IETF drafts, NSF awards, NIH RePORTER

**Files:** Create `connectors/ietf.py`, `connectors/nsf.py`, `connectors/nih.py`, tests and fixtures for each (`ietf_page.json`, `nsf_page.json`, `nih_page.json`).

| | IETF drafts | NSF awards | NIH RePORTER |
|---|---|---|---|
| Request | `GET https://datatracker.ietf.org/api/v1/doc/document/?type=draft&time__gte=<ISO>&order_by=time&limit=100&format=json` | `GET http://api.nsf.gov/services/v1/awards.json?dateStart=MM/DD/YYYY&dateEnd=MM/DD/YYYY&offset=N&rpp=25&printFields=id,title,abstractText,date,startDate,fundProgramName,awardeeName,estimatedTotalAmt` | `POST https://api.reporter.nih.gov/v2/projects/search` with `{"criteria": {"date_added": {"from_date": D, "to_date": D}}, "offset": N, "limit": 500, "sort_field": "date_added", "sort_order": "asc"}` |
| Records in | `objects` | `response.award`; `offset` starts at 1 | `results`; total in `meta.total` |
| `external_id`, id | `name` without revision, `ietf` | `id`, `nsf_award` | `appl_id`, `nih_appl` |
| `kind` | `draft` | `award` | `award` |
| `url` | `https://datatracker.ietf.org/doc/<name>/` | `https://www.nsf.gov/awardsearch/showAward?AWD_ID=<id>` | `https://reporter.nih.gov/project-details/<appl_id>` |
| Text | `title`, `abstract` | `title`, `abstractText` | `project_title`, `abstract_text` |
| `published_at` | `time` | `date` | `date_added` |
| Other | `version` = `rev` | observations `program` (`fundProgramName`), `amount` | observations `activity_code`, `amount` (`award_amount`) |
| Paging | P5, by key: oldest first with no end bound. The next request's `time__gte` is the last record's `time`. If every record of a full page has the same `time`, the next request keeps that time and adds `offset` | P4: window from the cursor's day minus 7 to today, by offset | P4: window from the cursor's day minus 7 to today, by offset |
| Cursor | `{"time": <last record's time>}` on every page; the first request of a run starts 1 hour before it | `{"date": <yesterday>}` on the last page only | `{"date": <yesterday>}` on the last page only |
| Resume | none needed: the cursor is the position | `{"from", "to", "offset"}` | `{"from", "to", "offset"}` |
| Interval | 12 h | 24 h | 24 h |

The filter parameters (`time__gte`, `dateStart`, `date_added`) were not probed: the capture requests a three-day window and checks that every record's date lies inside it. A filter that is ignored puts the finding in the row's `planned` text; it does not become a full crawl.

**Task tests** (per connector): `test_parse_fixture`; `test_request_carries_the_cursor_window`; `test_pages_until_exhausted`; `test_error_document_raises_source_error`. Plus:

```python
def test_ietf_revision_is_a_version_of_the_same_item(): ...
async def test_ietf_next_request_starts_at_the_last_time_inclusive(): ...
async def test_ietf_full_page_of_one_timestamp_uses_an_offset(): ...
def test_nsf_offset_starts_at_one(): ...
async def test_nsf_cursor_is_yesterday_and_only_on_the_last_page(): ...
async def test_nsf_resume_continues_the_same_window_at_its_offset(): ...
async def test_nih_resume_continues_the_same_window_at_its_offset(): ...
def test_nih_activity_code_is_kept(): ...        # R43 and R44 are the SBIR codes Task 25 needs
def test_every_record_has_a_public_url(): ...    # parametrised over the three fixtures; ids_from_url gives the id back
```

Commit: `git commit -m "Add IETF, NSF and NIH connectors"`

---

### Task 13: Stack Exchange, Federal Register, CPSC recalls

**Files:** Create `connectors/stackexchange.py`, `connectors/federal_register.py`, `connectors/cpsc.py`, tests and fixtures (`se_page.json`, `se_backoff.json`, `fr_page.json`, `cpsc_page.json`).

**Stack Exchange** (role `problem`, 6 h). `GET https://api.stackexchange.com/2.3/questions?site={site}&order=asc&sort=creation&fromdate={epoch}&pagesize=100&page=1&filter=withbody`. Sites from the config (proposal: `electronics`, `robotics`, `iot`, `arduino`, `raspberrypi`, `engineering`, `dsp`, `3dprinting`). The partition is the site; cursor `{"sites": {<site>: <epoch of the last question read>}}`. Paging by key (P5): every page moves its site's entry to the last question's `creation_date`, and the next request starts there, inclusive; a full page of one second uses `page=2`. One site's failure is a warning (P8). `external_id` and id `se` = `site:question_id`; `kind = "question"`; `url` = `link`; `title` with HTML entities decoded; `body` through `extraction.html_to_text`; `creation_date` → `published_at`; observations `score`, `views`, `answers` with `only_on_change`; `evidence` with the title and the first 1,000 characters of the text and `author_key = "se:<site>:<owner.user_id>"`. An answer that carries `backoff`, or `quota_remaining` of 5 or less, is yielded as a page first (P7); then `BudgetExhaustedError` is raised, for the `backoff` seconds or until the next UTC midnight. Anonymous quota is 300 requests a day; the fetcher's budget of 12 an hour stays under it. With `stackexchange_key` set, the key is sent.

**Federal Register** (role `problem`, 24 h). `GET https://www.federalregister.gov/api/v1/documents.json?conditions[type][]=RULE&conditions[type][]=PRORULE&conditions[publication_date][gte]=YYYY-MM-DD&order=oldest&per_page=100&page=N`. More pages while `next_page_url` is set. `external_id` and id `fr` = `document_number`; `kind` = `rule` or `proposed_rule`; `url` = `html_url`; `title`, `abstract`; `publication_date`; observations `effective_on` and `comments_close_on` (the date as `value`) and `agencies`. No evidence row: a rule is a trigger, not a statement of need. Paging by P4: the window starts at the cursor's day; resume `{"from", "page"}`; the last page carries the cursor `{"date": <yesterday>}`.

**CPSC recalls** (role `problem`, 24 h). `GET https://www.saferproducts.gov/RestWebServices/Recall?format=json&RecallDateStart=YYYY-MM-DD`. The answer is one list, so one page. `external_id` and id `cpsc` = `RecallID`; `kind = "recall"`; `url` = `URL`; `Title`; body = `Description`, then hazard and injury names; `RecallDate`; `evidence` with the first hazard text and `author_key = "cpsc"`. The request starts 14 days before the cursor; the page carries the cursor `{"date": <yesterday>}`.

**Task tests:** per connector `test_parse_fixture`, `test_request_carries_the_cursor`, `test_error_document_raises_source_error`. Plus:

```python
def test_se_title_entities_are_decoded(): ...                    # "Why doesn&#39;t ..." -> "Why doesn't ..."
async def test_se_next_request_starts_at_the_last_question_inclusive(): ...
async def test_se_backoff_page_is_yielded_before_the_deferral(): ...     # fixture se_backoff.json: its records are stored
async def test_se_low_quota_defers_until_midnight_after_yielding(): ...
async def test_se_one_bad_site_is_a_warning_and_keeps_its_cursor(): ...
async def test_se_budget_error_is_not_turned_into_a_warning(): ...
def test_fr_dates_become_observations(): ...
def test_fr_rule_has_no_evidence_row(): ...
async def test_fr_resume_continues_the_same_window_at_its_page(): ...
def test_cpsc_evidence_is_the_hazard_text(): ...
def test_every_problem_record_with_evidence_has_quote_author_and_url():   # parametrised over the issue, question and recall fixtures
```

Commit: `git commit -m "Add Stack Exchange, Federal Register and CPSC connectors"`

---

### Task 14: Hacker News

**Files:** Create `connectors/hackernews.py`, `tests/connectors/test_hackernews.py`, fixture `hn_front_page.json` (and `hn_item.json` if the fallback is used).

Role `attention`, `snapshot = True`, `interval_hours = 1`. `GET https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=100`. This endpoint was not probed. If its capture fails, use the probed one and record that in the fixture README: `GET https://hacker-news.firebaseio.com/v0/topstories.json`, then `/v0/item/{id}.json` for the first 60 ids.

| Field | Algolia | Firebase fallback |
|---|---|---|
| `external_id`, id `hn` | `objectID` | `id` |
| `title`, body | `title`, `story_text` | `title`, `text` |
| `published_at` | `created_at_i` | `time` |
| the story's target | `url` | `url` |
| observations (`only_on_change`) | `points`, `num_comments` as `comments` | `score` as `points`, `descendants` as `comments` |

`kind = "story"`. The record's own `url` is `https://news.ycombinator.com/item?id=<id>`. For a story with a target: link `("discusses", scheme, value)` for each id of `ids_from_url(target)`.

**Task tests:**

```python
def test_parse_fixture(): ...
def test_story_about_an_arxiv_paper_links_to_it(): ...           # target https://arxiv.org/abs/2611.01234 -> ("discusses","arxiv","2611.01234")
def test_text_post_without_target_has_no_link(): ...
def test_record_url_is_the_hn_item_page(): ...
async def test_points_are_recorded_once_per_change(db): ...      # two runs, same points -> one observation; changed -> two
async def test_link_resolves_to_an_already_stored_item(db): ...
```

Commit: `git commit -m "Add the Hacker News attention connector"`

---

## Phase C — Retrieval, trace, governor

### Task 15: Embeddings

**Files:**
- Create: `server/src/tnl/embed.py`, `server/tests/test_embed.py`
- Modify: `server/src/tnl/smoke.py` (import `model_cache_dir`, `EMBED_MODEL`, `EMBED_DIM` from `tnl.embed`; keep the names importable from `tnl.smoke`), `server/src/tnl/runtime.py` (`Runtime.embedder`, handler `embed.missing`, schedule `embed.missing` every 600 s added to `all_schedules`, `rebuild_vec_index` at start), `server/src/tnl/intake.py` (a run with new items enqueues `embed.missing` with the schedule's dedupe key, `schedule:embed.missing`, so only one such job is ever active)

**Interfaces:**
- Produces:

```python
EMBED_MODEL = "BAAI/bge-small-en-v1.5"; EMBED_DIM = 384; EMBED_BODY_CHARS = 2000
def model_cache_dir() -> Path
class Embedder(Protocol):
    model: str; revision: str; dim: int
    def embed_passages(self, texts: Sequence[str]) -> np.ndarray      # shape (n, dim), float32, unit length
    def embed_query(self, text: str) -> np.ndarray                    # shape (dim,)
class FastEmbedEmbedder:                                              # loads the model on first use; revision = "fastembed-<version>"
    def __init__(self, model: str = EMBED_MODEL) -> None
def embedding_text(title: str, body: str) -> str                      # title, blank line, body[:EMBED_BODY_CHARS]
@dataclass(frozen=True)
class EmbedStats: embedded: int; failed: int; remaining: int
def missing_count(s, model: str) -> int
def embed_missing(db: Database, embedder: Embedder, *, now: datetime, batch: int = 64, limit: int = 2000) -> EmbedStats
def rebuild_vec_index(db: Database) -> int     # creates item_vec if absent, adds every vector it lacks; 0 without sqlite-vec
def make_handlers(db: Database, embedder: Embedder) -> dict[str, Handler]    # {"embed.missing": ...}
```

Rules: what is embedded is the item's own title and abstract, never a model's summary. Items of sources with role `technology` or `problem` are embedded; `attention` items are not. An item is "missing" when no `embeddings` row exists for it and the embedder's model: there is no "embedded" flag that could be wrong. Each batch is one transaction: `embeddings` rows, `item_vec` rows when `db.vec_available`, and a trace row `embed / embedded` per item. A batch that raises is embedded again one item at a time: an item that still fails gets a trace row `embed / failed` and a row in `embed_failures`, and stays missing; the others are stored. Items with a failure in the last 24 hours are passed over when the next ones are chosen, so failing items can never hold back the items behind them. The handler runs `embed_missing` in a thread, emits `embed.progress`, and raises `RetryLater(0, …)` while items remain and the run embedded at least one. It raises an error only when the embedder cannot embed a fixed probe sentence: that, and not a run of bad items, means the model itself is broken. Queries use FastEmbed's `query_embed`, passages `embed`.

Known limits to state in the module docstring: bodies are cut at 2,000 characters and the model at 512 tokens; exact search over all vectors is fine for the first year (about 1.8 million vectors at 5,000 a day) and must be revisited before that.

- [ ] **Step 1: Write the failing tests** (a `FakeEmbedder` that hashes text to a unit vector; one test with the real model, sharing one load).

```python
def test_embedding_text_is_title_then_body_cut_at_2000(): ...
def test_missing_items_get_vectors_and_trace_rows(db): ...
def test_attention_items_are_not_embedded(db): ...
def test_second_run_embeds_nothing(db): ...
def test_embed_failure_leaves_items_missing_not_marked(db):       # one item of batch 2 always fails -> only that item is
    ...                                                           # missing, with a failed trace row; every other item has a vector
def test_broken_model_fails_the_job_and_marks_nothing(db): ...    # the probe sentence fails -> the handler raises, no embeddings row
def test_failed_items_do_not_block_the_items_behind_them(db): ... # 5 always-failing items first, limit 5 -> the next run embeds the 6th
def test_embed_schedule_is_part_of_all_schedules(tmp_path): ...
def test_limit_reports_what_remains(db): ...
def test_without_vec_only_the_canonical_table_is_written(tmp_path): ...   # Database(load_vec=False)
def test_vec_index_is_rebuilt_from_the_canonical_table(tmp_path): ...     # embed without the extension, reopen with it -> same rows
async def test_run_with_new_items_enqueues_one_embed_job(db): ...
def test_vectors_are_unit_length_float32(db): ...
def test_real_model_gives_384_dimensions(): ...
def test_smoke_still_exports_model_cache_dir(): from tnl.smoke import model_cache_dir, EMBED_MODEL
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean; `uv run tnl smoke` still returns 0.
- [ ] **Step 5: Commit.** `git commit -m "Add local embeddings as a queue job with no embedded flag"`

---

### Task 16: Hybrid search

**Files:**
- Create: `server/src/tnl/search.py`, `server/tests/test_search.py`, `server/tests/test_search_golden.py`

**Interfaces:**
- Produces:

```python
RRF_K = 60; CANDIDATES = 200
@dataclass(frozen=True)
class SearchHit: item_id: int; score: float; keyword_rank: int | None; vector_rank: int | None
@dataclass(frozen=True)
class SearchResult: hits: list[SearchHit]; vector_used: bool; note: str | None
def fts_query(text: str) -> str | None
def keyword_search(s, text: str, *, limit: int = CANDIDATES, roles: Sequence[str] | None = None) -> list[int]
def vector_search(db: Database, s, query: np.ndarray, *, limit: int = CANDIDATES, roles: Sequence[str] | None = None) -> list[int]
def rrf(rankings: Sequence[Sequence[int]], *, k: int = RRF_K) -> list[tuple[int, float]]
def search(db: Database, embedder: Embedder | None, text: str, *, limit: int = 50,
           roles: Sequence[str] | None = ("technology", "problem")) -> SearchResult
```

Rules:
- `fts_query` takes the runs of letters and digits in the text, wraps each in double quotes and joins them with `OR`. No character of the user's text reaches FTS5 unquoted. No token → `None`, and keyword search returns nothing.
- `keyword_search` orders by `bm25(items_fts, 4.0, 1.0, 1.0)`. The third column is `latest_text`, so a term that only a later version contains still finds the item.
- `vector_search` uses `item_vec` when `db.vec_available`, otherwise a NumPy cosine scan of `embeddings`. With a role filter it doubles the number of neighbours asked for until `limit` eligible items are found or every vector has been seen.
- `rrf` score is the sum over rankings of `1 / (k + rank)`, rank from 1; ties break on the lower item id.
- `search` with no embedder, or one that raises, returns keyword results with `vector_used = False` and a `note` saying why. While items still lack a vector, `note` gives their number, so a search over a partial index does not look complete. It never raises for bad input.

- [ ] **Step 1: Write the failing tests.**

```python
# test_search.py
def test_fts_query_quotes_every_token(): assert fts_query('C++ AND (NOT -low-power:*') == '"C" OR "AND" OR "NOT" OR "low" OR "power"'
def test_fts_query_of_punctuation_is_none(): assert fts_query("  ()*:- ") is None
@pytest.mark.parametrize("text", ['"', "a:b", "NEAR(", "-x", "x*", "3.2×", "naïve Bayes", "x" * 5000, ""])
def test_search_never_raises_on_odd_input(db, text): search(db, None, text)
def test_rrf_scores(): assert rrf([[1, 2], [2, 3]])[0] == (2, pytest.approx(1 / 62 + 1 / 61))
def test_hit_carries_its_rank_in_each_channel(db): ...
def test_search_without_embedder_is_keyword_only_and_says_so(db):     # vector_used is False, note is set, hits are not empty
def test_embedder_that_raises_degrades_instead_of_failing(db): ...
def test_note_counts_items_without_a_vector(db): ...
def test_numpy_fallback_matches_sqlite_vec(tmp_path): ...             # same top 10 with and without the extension
def test_role_filter_excludes_attention_items(db): ...
def test_role_filter_still_finds_an_eligible_neighbour_far_down_the_list(db): ...
def test_term_only_in_a_later_version_finds_the_item(db): ...
```

`test_search_golden.py` loads the 266 items of `server/bench/screen_v0.json` into a module-scoped database with the real embedder, then checks the five fixed queries. **The queries and the criterion are fixed here. If one fails, report it; do not change the query, the weights or the criterion.**

| Query | Expected item | Criterion |
|---|---|---|
| `Gaussian Splatting` | A001 | within the first 10 hits |
| `wake word detection on a tiny low-power chip` | A008 | within the first 10 hits, and `vector_rank <= 3` |
| `"1-bit" LLMs: 1.58 bits (ternary weights)` | A018 | within the first 10 hits |
| `speech-to-text trained on 680,000 hours of weakly labelled audio` | A029 | within the first 10 hits |
| `robot arms teleoperation cheap hardware` | A013 or A021 | within the first 10 hits |

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean. Write the five expected items' ranks (keyword, vector, fused) into the commit body.
- [ ] **Step 5: Commit.** `git commit -m "Add hybrid search with five fixed queries"`

---

### Task 17: Trace, "Why not?", the missed log and screen batches

**Files:**
- Create: `server/src/tnl/trace.py`, `server/tests/test_trace.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class BatchView: batch_id: int; purpose: str; backend: str; model: str; prompt_version: str; seed: int
                 position: int; neighbours: list[tuple[int, str, int]]      # (item id, title, position), in batch order
@dataclass(frozen=True)
class ScreenView: verdict: str; claim: dict[str, Any]; at: datetime; batch: BatchView
@dataclass(frozen=True)
class Status: ingested: bool; embedded: bool; screened: bool; shown: bool; fell_out_at: str | None; explanation: str
@dataclass(frozen=True)
class TraceView:
    item: Item; ids: list[tuple[str, str]]; sightings: list[tuple[str, datetime]]      # (source key, first seen)
    versions: list[Observation]; observations: list[Observation]                       # latest per (source, kind)
    links_out: list[Link]; links_in: list[Link]; evidence: list[DemandEvidence]
    screens: list[ScreenView]; events: list[Trace]; status: Status
@dataclass(frozen=True)
class WhyNot:
    outcome: str                                       # "found" | "candidates" | "not_ingested"
    parsed: list[tuple[str, str]]; traces: list[TraceView]
    candidates: list[tuple[int, str]]; reasons: list[str]
    mentioned_by: list[tuple[int, str]]                # stored items whose links point at the reference
SCHEME_SOURCES: dict[str, tuple[str, ...]]             # id scheme -> registry keys of the sources that carry it
def build_trace(s, item_id: int) -> TraceView
def why_not(db: Database, s, reference: str, *, now: datetime) -> WhyNot
def record_missed(s, reference: str, note: str, *, now: datetime) -> int
def coverage_gaps(s, source_id: int, *, now: datetime, factor: float | None = None) -> list[tuple[datetime, datetime]]
def record_batch(s, item_ids: Sequence[int], *, purpose: str, backend: str, model: str, prompt_version: str,
                 schema_version: str, seed: int, now: datetime, job_id: int | None = None) -> int
def record_screen_results(s, batch_id: int, results: Mapping[int, tuple[str, dict[str, Any]]], *, now: datetime) -> None
```

Rules:
- `record_batch` shuffles the ids with `random.Random(seed)` and stores each position. Step 2's screen job receives only the batch id, so a retry screens the same neighbours in the same order. `record_screen_results` writes one `screen_results` row and one trace row (`screen / verdict`, with `batch_id`) per item, and refuses an id that is not a member of the batch.
- `Status` in step 1: an item with no screen result has `fell_out_at = "screen"` and `explanation = "Not screened yet: screening starts in step 2."`. It is never blank.
- `why_not`: parse the reference; any id found in `item_ids` → `found` with one trace per item. A reference that parsed to no id is treated as text: its top 5 keyword matches → `candidates`, or `not_ingested` with the reason "Nothing stored matches this text." A reference that parsed to an id and was not found → `not_ingested`, with reasons built from local data only (no request is made for a pasted reference). `mentioned_by` lists the stored items whose links point at the reference while no item for it exists: a Hacker News story about a paper that was never ingested is the strongest sign of a miss. The candidate sources come from the URL's host in the registry rows' `hosts` first, then from the id's scheme (`SCHEME_SOURCES`; a scheme can have several, as `doi` has `biorxiv` and `medrxiv`):
  - no source matches: "No source reads this kind of reference yet."
  - a candidate source is not runnable: the state and its `state_reason`;
  - an `arxiv` id whose year and month are earlier than the month in which the arXiv source's first successful run began its window: "Submitted before intake began in <month>." An id of that month or later never gets this reason;
  - coverage gaps of that source: "No successful run between <from> and <to>.";
  - none of these: "The source was running. This may be a miss: record it."
- `record_missed` stores the reference with `failing_stage = "ingest"` when nothing was found, else the status's `fell_out_at`. Step 2 turns these rows into benchmark cases.
- `coverage_gaps` lists every interval between two successful runs longer than `factor` times the source's interval, and the interval since the last success when it too is longer than that. The time from the source's creation to its first success counts as an interval. With `factor=None` a snapshot source uses 1.5, because a poll it missed is lost for good, and a cursor source uses 3.0, because it makes up its gap on the next run.

- [ ] **Step 1: Write the failing tests.**

```python
def test_trace_of_a_known_item_is_complete(db):          # ids, sighting per source, stored and embedded events, status
def test_trace_lists_versions_without_changing_the_item(db): ...
def test_batch_positions_are_reproducible_from_the_seed(db): ...
def test_screen_trace_names_model_prompt_batch_and_neighbours(db):
    # record_batch of 10 items, record_screen_results -> build_trace(item).screens[0].batch has 9 neighbours,
    # the model, the prompt version and this item's position
def test_same_item_in_two_batches_shows_both_verdicts(db): ...     # the one-in-ten flip must be visible, not averaged
def test_result_for_a_non_member_is_refused(db): ...
def test_unscreened_item_says_so(db): ...                 # fell_out_at == "screen", explanation mentions step 2
def test_why_not_finds_by_any_id_form(db): ...            # stored as arxiv 2611.01234; pasted as the abs URL and as the DOI
def test_why_not_finds_an_item_by_its_page_url(db): ...   # a stored issue, pasted as its github.com/.../issues/N address
def test_unresolved_link_target_is_not_found_but_lists_who_mentions_it(db): ...
def test_snapshot_source_shows_a_gap_after_two_missed_polls(db): ...   # hourly, successes at 00:00 and 02:30 -> one gap
def test_time_before_the_first_success_is_a_gap(db): ...
def test_arxiv_id_of_the_intake_month_is_never_called_too_old(db): ...
def test_why_not_offers_title_candidates(db): ...
def test_why_not_explains_a_blocked_source(db): ...       # an OpenReview URL -> reason carries "HTTP 403 without a token"
def test_why_not_reports_a_coverage_gap(db): ...
def test_why_not_makes_no_request(db): ...                # a pasted URL is parsed, never fetched
def test_gap_after_a_long_sleep_is_listed(db):            # successes at T and T+30h on a 6 h source -> one gap (T, T+30h)
def test_missed_item_is_stored_with_its_failing_stage(db): ...
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean.
- [ ] **Step 5: Commit.** `git commit -m "Add decision traces, the Why-not lookup and screen batch records"`

---

### Task 18: AI governor

**Files:**
- Create: `server/src/tnl/llm/governor.py`, `server/tests/llm/test_governor.py`
- Modify: `server/src/tnl/runtime.py` (`Runtime.governor`)

**Interfaces:**
- Consumes: `LLMBackend`, `LLMResult`, `LLMLimitError` and the other error classes of `tnl.llm.base`; `LlmCall`, `LlmCache`, `LlmBackendState`; `Settings`.
- Produces:

```python
@dataclass(frozen=True)
class Cap: daily_calls: int | None; daily_items: int | None; hours: tuple[int, int] | None; scheduled_allowed: bool
           enabled: bool = True
def caps_from_settings(settings: Settings) -> dict[str, Cap]
class GovernorRefusal(Exception): reason: str; retry_at: datetime | None
@dataclass(frozen=True)
class BackendStatus: backend: str; calls_today: int; items_today: int; cap: Cap; paused_until: datetime | None
                     manual_resume: bool; reason: str | None
class Governor:
    def __init__(self, db: Database, caps: Mapping[str, Cap], *, clock: Callable[[], datetime] = utcnow,
                 local_tz: tzinfo | None = None) -> None
    async def call(self, backend: LLMBackend, *, purpose: str, prompt_version: str, system: str, prompt: str,
                   schema: dict[str, Any], items: int, model: str | None = None, timeout_s: float = 300.0,
                   scheduled: bool = True) -> LLMResult
    def resume(self, backend: str) -> None
    def status(self) -> list[BackendStatus]
```

Caps from settings: `ollama` no cap; `codex` 5 calls and 50 items a day, hours 01:00 to 07:00; `claude` not `enabled` until `claude_billing_confirmed`, then 6 calls and 60 items a day; `agy` never scheduled. The day is the local calendar day.

Order inside `call`: (1) cache lookup by SHA-256 of backend, model, prompt version, the schema as canonical JSON, system and prompt: a hit returns the stored result and logs a `cached` row; (2) a paused backend → `GovernorRefusal`; (3) any call on a backend that is not `enabled` → refusal (for Claude the reason is "the owner has not confirmed how the reported cost is billed"); a scheduled call on a backend where `scheduled_allowed` is false → refusal; (4) a scheduled call outside `hours` → refusal with `retry_at`; (5) a call that would pass a daily cap → refusal with `retry_at` at the next local midnight; (6) the call. Every outcome writes one `llm_calls` row. `LLMLimitError` pauses the backend until `reset_at` (the adapters give it as naive local time; the governor reads it in `local_tz` and stores aware UTC), or with `manual_resume = True` when the message gave no time, emits `llm.paused`, and is re-raised. **Nothing is retried.** `scheduled=False` (the owner asked for this call) skips check 4 and the `scheduled_allowed` test. It does not open a backend that is not `enabled`: the governor refuses every Claude call until billing is confirmed.

- [ ] **Step 1: Write the failing tests** (fake backends).

```python
async def test_cache_hit_makes_no_second_call(db): ...
async def test_changed_prompt_version_misses_the_cache(db): ...
async def test_every_claude_call_is_refused_until_billing_is_confirmed(db):
    ...                                                   # scheduled and owner calls, default settings -> GovernorRefusal;
                                                          # the backend was never called
async def test_naive_local_reset_time_is_stored_as_aware_utc(db): ...
async def test_confirmed_claude_is_capped_at_six_calls_and_sixty_items(db): ...
async def test_codex_outside_its_hours_is_refused_with_retry_at(db): ...
async def test_codex_sixth_call_of_the_day_is_refused(db): ...
async def test_item_cap_counts_items_not_calls(db): ...   # two Codex calls of 30 items: the second is refused (50 a day)
async def test_limit_error_pauses_until_reset_and_is_not_retried(db): ...
async def test_limit_without_a_time_needs_manual_resume(db): ...
async def test_paused_backend_refuses_owner_calls_too(db): ...
async def test_owner_call_skips_hours_but_not_caps(db): ...
async def test_agy_is_never_scheduled(db): ...
async def test_every_outcome_writes_one_llm_calls_row(db): ...
async def test_caps_reset_at_local_midnight(db): ...
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean.
- [ ] **Step 5: Commit.** `git commit -m "Add the AI governor: caps, pause on limit, cache"`

---

## Phase D — API and interface

### Task 19: API application and `tnl serve`

**Files:**
- Create: `server/src/tnl/api/__init__.py`, `app.py`, `schemas.py`, `routes_items.py`, `routes_trace.py`, `routes_sources.py`, `routes_health.py`, `server/src/tnl/serve.py`, `server/tests/api/__init__.py`, `conftest.py`, `test_items.py`, `test_trace_api.py`, `test_sources_api.py`, `test_app.py`, `test_openapi_snapshot.py`, `server/openapi.json`
- Modify: `server/pyproject.toml` (add `fastapi>=0.165`, `uvicorn>=0.55`), `server/src/tnl/cli.py` (`COMMAND_MODULES` gains `tnl.serve`; no subcommand runs `serve`), `server/tests/test_cli.py` (the no-argument test), `server/src/tnl/runtime.py` (complete `build_runtime`), `server/README.md`

**Interfaces:**
- Consumes: everything above through `Runtime`.
- Produces: `create_app(runtime: Runtime | None, *, run_background: bool = True) -> FastAPI` (`None` only for `tnl openapi`, which opens no database); CLI `tnl serve [--port N] [--no-worker]` and `tnl openapi --out FILE`.

| Method and path | `operation_id` | Returns |
|---|---|---|
| GET `/api/health` | `getHealth` | versions, SQLite version, `vec_available`, queue counts, embedder state |
| GET `/api/items` (`role`, `source`, `kind`, `since`, `before_id`, `limit` ≤ 200) | `listItems` | `ItemPage`: items newest first, `next_before_id` |
| GET `/api/items/{id}` | `getItem` | `ItemDetail` |
| GET `/api/items/{id}/trace` | `getItemTrace` | `TraceOut` |
| POST `/api/why-not` `{reference}` | `whyNot` | `WhyNotOut` |
| POST `/api/missed` `{reference, note}` | `recordMissed` | `{id}` |
| GET `/api/search` (`q`, `limit` ≤ 100, `role`) | `searchItems` | `SearchOut`: hits with item summary, score, both ranks; `vector_used`; `note` |
| GET `/api/sources` | `listSources` | `SourcesOut`: per source its state, note, next run, last success, last error, failure streak, `items_total`, `items_24h` (both counted from `item_sources`, so a source is credited for an item that another source delivered first), unresolved rejected records, last run, coverage gaps; and `backlog`: queue counts, dead jobs, `unembedded`, `unscreened`; and governor status |
| POST `/api/sources/{key}/run` | `runSource` | 202 with the job id; 409 with the reason for a source that is not active or trial |
| POST `/api/sources/{key}/state` `{state: "active" \| "paused"}` | `setSourceState` | the source; 409 for `planned`, `blocked`, `needs_key`, `needs_contact` |
| POST `/api/llm/{backend}/resume` | `resumeBackend` | governor status |

Rules: every response has a Pydantic model in `schemas.py`; `ItemSummary` carries `id`, `title`, `kind`, `role`, `source_key`, `url`, `published_at`, `first_seen_at`, `ids`, `embedded`, `screened`. `tnl serve` takes `instance_lock` first, then calls `build_runtime` and `Runtime.recover()`; the lifespan starts the worker and the scheduler as tasks. On shutdown the worker's stop of Task 4 runs, so no job is left leased. `runSource` enqueues `source.fetch` with the dedupe key the schedule uses (`schedule:source:<key>`), so a manual and a scheduled run of one source never overlap; when that key is already active it returns the active job's id. `setSourceState` sets `owner_state` and calls `sync_schedules` with `all_schedules` in the same transaction: a paused source is not scheduled, a run in progress stops after the page it holds (Task 7), and a resumed source is scheduled without a restart. `TrustedHostMiddleware` allows `127.0.0.1` and `localhost` only; there is no CORS. Uvicorn runs with `host=HOST` and one worker. When `web/dist` exists it is served at `/` with `index.html` for unknown paths; when it does not, `/` returns a plain page that says how to build it. Database work in routes runs in the thread pool (plain `def` routes).

- [ ] **Step 1: Write the failing tests** (`TestClient` with `run_background=False` on a seeded database).

```python
def test_items_are_newest_first_and_page_by_before_id(client): ...
def test_items_default_excludes_attention_sources(client): ...
def test_limit_over_200_is_rejected(client): ...                # 422
def test_trace_of_a_known_item_has_every_part(client):          # ids, sightings, events, status.explanation
def test_trace_of_unknown_item_is_404(client): ...
def test_why_not_found_candidates_and_not_ingested(client): ...
def test_search_returns_ranks_and_vector_flag(client): ...
def test_sources_list_has_counts_per_connector(client):         # items_total and items_24h equal the seeded numbers
def test_sources_list_shows_blocked_sources_with_their_reason(client): ...
def test_run_on_a_blocked_source_is_409(client): ...
def test_pausing_disables_the_schedule_and_resuming_restores_it(client): ...
def test_shared_item_counts_for_both_sources(client): ...
def test_stopping_the_app_leaves_no_leased_job(tmp_path): ...    # stop while a selftest job runs -> the job is queued again
def test_run_enqueues_one_job(client): ...                      # twice -> the second call returns the same active job
def test_foreign_host_header_is_refused(client): ...            # Host: evil.example -> 400
def test_root_without_a_build_explains_how_to_build(client): ...
def test_tnl_without_arguments_dispatches_to_serve(monkeypatch): ...   # serve handler replaced by a stub
def test_openapi_snapshot_is_current():                         # app.openapi() == server/openapi.json; the failure message
    ...                                                         # says: uv run tnl openapi --out openapi.json
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean. `uv run tnl` starts; `curl http://127.0.0.1:8600/api/health` answers; Ctrl+C stops it with no leased job left (`uv run tnl queue counts`).
- [ ] **Step 5: Commit.** `git commit -m "Add the API application and make tnl start the server"`

---

### Task 20: Live progress over SSE

**Files:**
- Create: `server/src/tnl/api/routes_events.py`, `server/tests/api/test_events_api.py`
- Modify: `server/src/tnl/api/app.py` (include the router)

**Interfaces:**
- Produces: GET `/api/events` (`response_class=EventSourceResponse`, left out of the OpenAPI schema), and `async def event_stream(db: Database, last_id: int | None, *, poll_s: float = 0.5, stop: asyncio.Event | None = None) -> AsyncIterator[ServerSentEvent]`.

Rules: `last_id` comes from the `Last-Event-ID` header, else the `since` query parameter, else none. None → start after the newest event (no replay). A `last_id` older than the oldest kept event → one `reset` event (the client refetches), then continue from the newest. Each event is sent with `id` = the row id, `event` = the row's type, `data` = the row's data. The loop reads `read_since` in the thread pool, sleeps `poll_s` when nothing came, and ends when the client disconnects. Event types of step 1: `source.run.started`, `source.run.finished`, `items.stored`, `embed.progress`, `job.dead`, `llm.paused`, `reset`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_new_connection_gets_only_new_events(db): ...
async def test_reconnect_replays_everything_after_last_id(db):    # events 1..5 exist, last_id=2 -> ids 3, 4, 5 in order
async def test_replay_survives_a_restart(tmp_path): ...           # write events, dispose the Database, open a new one, replay
async def test_last_id_older_than_retention_sends_reset(db): ...
async def test_event_of_a_rolled_back_transaction_is_never_sent(db): ...
async def test_stream_ends_when_stop_is_set(db): ...
def test_events_route_is_not_in_the_openapi_schema(client): ...
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify** → pass, clean. With the server running, `curl -N http://127.0.0.1:8600/api/events` prints a `source.run.finished` event after `uv run tnl sources run arxiv`.
- [ ] **Step 5: Commit.** `git commit -m "Add live progress over SSE with replay"`

---

### Task 21: Web scaffold: tokens, primitives, typed client

**Files:**
- Create: `web/` (Vite React TypeScript scaffold), `web/src/design/tokens.css`, `web/src/design/ui/*` (below), `web/src/design/boundary.test.ts`, `web/src/api/generated/` (Orval output, committed), `web/src/api/events.ts`, `web/src/api/events.test.ts`, `web/src/routes/__root.tsx`, `web/orval.config.ts`, `web/biome.json`, `web/README.md`
- Modify: root `.gitignore` (`web/node_modules/`, `web/dist/`)

**Interfaces:**
- Consumes: `server/openapi.json`, `/api/events`.
- Produces:
  - npm scripts: `dev` (Vite with `/api` proxied to `http://127.0.0.1:8600`), `build`, `api` (Orval reads `../server/openapi.json` → `src/api/generated`; client `react-query` over `fetch`; hooks named after the operation ids), `check` (`tsc --noEmit`, `biome check`, `vitest run`).
  - `useEventStream(handlers: Partial<Record<EventType, (data: unknown) => void>>): { connected: boolean }`: one `EventSource` on `/api/events`; the browser resends `Last-Event-ID` by itself; on `reset` it invalidates every query.
  - Primitives in `web/src/design/ui/`, each a typed component with no data fetching: `AppShell` (navigation and main area), `PageHeader`, `Panel`, `Stack`, `Inline`, `Split`, `DataTable` (column definitions, virtualised rows through TanStack Virtual, keyboard row selection through React Aria), `FilterBar`, `Select`, `TextField`, `Button`, `Badge` (`tone`: neutral, info, ok, warn, danger), `StatusDot`, `KeyValue`, `Timeline`, `EmptyState`, `Notice`.

Rules:
- `tokens.css` is the only file that holds a colour, a font, a size or a spacing value. It defines semantic custom properties (`--tnl-bg`, `--tnl-surface`, `--tnl-border`, `--tnl-text`, `--tnl-text-muted`, `--tnl-accent`, `--tnl-ok`, `--tnl-warn`, `--tnl-danger`, a 4 px spacing scale, two radii, a type scale, `--tnl-row-height`) for `[data-theme="dark"]` and `[data-theme="light"]`, and maps them into Tailwind 4 with `@theme`, after clearing Tailwind's default palette (`--color-*: initial`). So `bg-blue-500` does not exist; `bg-surface` does.
- **The values in step 1 are provisional and say so in the file's first line**: system fonts, neutral greys, one accent. They decide nothing about the final look; the design pass (Task 26 and after) replaces this file and the insides of `design/ui/`.
- `features/` and `routes/` compose primitives and pass data and semantic props (`tone`, `density`, `gap`). They contain no `className`, no `style`, no colour, and do not import `react-aria-components` or Tailwind.
- No decorative animation. No dependency is added before it is used: Motion, Observable Plot and regl-scatterplot wait for the steps that need them.
- React Compiler through `@rolldown/plugin-babel` with `reactCompilerPreset()`.
- Use the versions `npm create vite@latest` and `npm install` resolve on the day; commit `package-lock.json`. If Orval does not run on the scaffold's TypeScript major, pin TypeScript to the major named in Orval's `peerDependencies` and say so in `web/README.md`.

- [ ] **Step 1: Scaffold** from the repository root with `npm create vite@latest web -- --template react-ts` (the folder must not exist yet). Add: `@tanstack/react-router`, `@tanstack/react-query`, `@tanstack/react-virtual`, `react-aria-components`, `tailwindcss`, `@tailwindcss/vite`; dev: `@tanstack/router-plugin`, `orval`, `@biomejs/biome`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/user-event`, `@rolldown/plugin-babel`, `@babel/core`, `babel-plugin-react-compiler`. Configure Biome, Vitest, Tailwind 4, the compiler preset and the proxy.
- [ ] **Step 2: Write the failing tests.**

```ts
// design/boundary.test.ts — reads every file under src/features and src/routes, test files excluded
it("has no className, style or colour in data views", ...)          // /className=|style=\{|#[0-9a-f]{3,8}\b|rgb\(|hsl\(|oklch\(/i
it("imports no styling library in data views", ...)                 // react-aria-components, tailwind
it("keeps every colour and size in tokens.css", ...)                // no hex colour or px/rem literal in src/design/ui/**
// api/events.test.ts — a fake EventSource
it("dispatches events by type", ...)
it("invalidates all queries on reset", ...)
it("reports connected and disconnected", ...)
// design/ui/DataTable.test.tsx
it("renders a header and one row per record from column definitions", ...)
it("calls onRowAction with the record on Enter", ...)
```

- [ ] **Step 3: Run.** `cd web && npm run check` → FAIL.
- [ ] **Step 4: Implement** tokens, primitives, the generated client (`npm run api`) and `useEventStream`.
- [ ] **Step 5: Verify.** `npm run check` clean; `npm run build` writes `web/dist`; the build output contains the compiler runtime (`grep -rl "compiler-runtime" web/dist/assets` finds a file); `uv run tnl` then serves the shell at `http://127.0.0.1:8600/`.
- [ ] **Step 6: Commit.** `git add web .gitignore && git commit -m "Add the web scaffold with a separate design layer and a typed client"`

---

### Task 22: Inbox and Trace / Why not? screens

**Files:**
- Create: `web/src/features/inbox/InboxView.tsx`, `useInbox.ts`, `columns.ts`, `inbox.test.tsx`; `web/src/features/trace/TraceView.tsx`, `WhyNotForm.tsx`, `traceModel.ts`, `trace.test.tsx`; `web/src/routes/index.tsx`, `web/src/routes/trace.tsx`, `web/src/routes/trace.$itemId.tsx`; `web/src/features/format.ts`, `format.test.ts`

**Interfaces:**
- Consumes: generated hooks `useListItems`, `useSearchItems`, `useGetItemTrace`, `useWhyNot`, `useRecordMissed`; `useEventStream`; the primitives of Task 21.
- Produces: routes `/` (Inbox), `/trace` (the lookup), `/trace/$itemId`.

**Inbox.** A `FilterBar` (role: technology, problem, all; source; kind; a text box) over a `DataTable`. Columns: title, source, kind, published, first seen, identifiers, state (embedded, screened). An empty text box lists newest first with `before_id` paging on scroll; a filled one calls search and adds a column with the hit's keyword and vector ranks, and a `Notice` with the search's `note` whenever it has one (keyword-only search, or vectors still missing). New items arriving over SSE raise a counter ("12 new") with a button that reloads; the list never moves under the reader. Activating a row opens its trace.

**Trace / Why not?** A `TextField` that accepts any reference, with the examples as placeholder text. The three outcomes:
- *found*: the item header, a `KeyValue` of ids and sources seen, the status line (its `explanation` as text), a `Timeline` of events oldest first, panels for versions, observations, links, evidence and screens. A screen row shows verdict, model, prompt version, batch id and the batch neighbours in order; with no screen yet the panel shows the status explanation instead of an empty table.
- *candidates*: a short list to choose from.
- *not_ingested*: the reasons as a list.

All three outcomes offer a "Record as missed" form with a note: an item that was stored, but that you met elsewhere first, is a miss too, and its failing stage is recorded.

- [ ] **Step 1: Write the failing tests** (Testing Library; the generated hooks mocked).

```ts
it("lists items and requests the next page with before_id", ...)
it("switches to search when text is entered and shows both ranks", ...)
it("says when the vector half of search was not used", ...)
it("shows the note of a search over a partial vector index", ...)
it("shows a new-items counter instead of reordering the list", ...)
it("opens the trace of the activated row", ...)
it("renders the three why-not outcomes", ...)
it("shows the status explanation where there is no screen result", ...)
it("shows batch neighbours in batch order", ...)
it("records a missed item with its note", ...)
it("offers to record a miss for a found item as well", ...)
it("formats UTC times in local time with the date", ...)            // format.ts
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify.** `npm run check` clean (the boundary test included); `npm run build`.
- [ ] **Step 5: Check in the browser pane** against the running server with real intake data: load the Inbox, scroll two pages, filter by source, search one of the five fixed queries, open a trace, paste an arXiv URL into Why not?, paste an OpenReview URL, record one missed item. Console free of errors. Note anything that is hard to read or scan in `docs/design/working-screens-notes.md` (Task 26 reads it); do not restyle here.
- [ ] **Step 6: Commit.** `git commit -m "Add the Inbox and Trace screens"`

---

### Task 23: Sources screen

**Files:**
- Create: `web/src/features/sources/SourcesView.tsx`, `useSources.ts`, `sourceModel.ts`, `sources.test.tsx`; `web/src/routes/sources.tsx`

**Interfaces:**
- Consumes: `useListSources`, `useRunSource`, `useSetSourceState`, `useResumeBackend`, `useEventStream`, the primitives.

**Content.** A table of every registry row, grouped by role: name, state (`Badge`: active, trial, paused, failing when the failure streak is 3 or more, planned, needs key, needs contact, blocked), last success, next run, items in total and in the last 24 hours, unresolved rejected records, the last run's outcome and counts, and the last error or the blocked reason as text. Actions per row: run now, pause, resume; disabled with the reason for rows that cannot run. A backlog panel: queue counts by kind and state, dead jobs with their error, items without a vector, items not screened. A coverage panel: the gaps of each source. An AI backends panel: calls and items today against the caps, pause state, resume. Run progress arrives over SSE: a running source shows as running and its counts update when `source.run.finished` arrives.

- [ ] **Step 1: Write the failing tests.**

```ts
it("groups sources by role and shows counts per connector", ...)
it("shows blocked and planned sources with their reason and no run button", ...)
it("marks a source failing after three failures without hiding it", ...)
it("updates a row when a run finishes over SSE", ...)
it("lists dead jobs with their error", ...)
it("shows the unembedded and unscreened backlog", ...)
it("shows that Claude is closed until billing is confirmed", ...)
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Verify.** `npm run check` clean; `npm run build`.
- [ ] **Step 5: Check in the browser pane:** every source of the registry is listed, blocked ones with their reason; "run now" on arXiv shows running and then new counts without a reload.
- [ ] **Step 6: Commit.** `git commit -m "Add the Sources screen"`

---

## Phase E — Gate

### Task 24: Step 1 verification, a live run and the reports

**Files:**
- Create: `docs/research/step1-intake.md`, `docs/research/step1-summary.md`, `docs/research/step1-decisions.md`
- Modify: `server/README.md` (commands, settings, the start command), `docs/research/step0-summary.md` (one line pointing at the step 1 summary)

- [ ] **Step 1: Full checks.** `cd server && uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy`; `cd web && npm run check && npm run build`. Record the counts.
- [ ] **Step 2: The spec's five checks**, each with its evidence written into `step1-summary.md`:
  1. `uv run tnl` starts with Docker not running (`docker ps` fails or shows nothing of this project).
  2. Kill and restart mid-run: `test_restart.py` passes five times, and by hand: start `uv run tnl`, trigger `tnl sources run arxiv`, end the process from Task Manager during the run, start again; then `uv run tnl queue counts` shows nothing leased, `uv run tnl db check` prints nothing, the interrupted run shows as `failed` with the error `interrupted`, the same job runs again to the outcome `ok`, and no identifier belongs to two items.
  3. Sources shows per-connector counts (a screenshot path or the JSON of `/api/sources`).
  4. "Why not?" returns a full trace for a known item: one arXiv item pasted as an `abs` URL.
  5. The five fixed search queries pass (`tests/test_search_golden.py`), with the three ranks of each expected item.
  Also: `uv run tnl label --help` and `uv run tnl smoke` still work; the 104 ported scraper tests pass.
- [ ] **Step 3: Live run of at least 24 hours** on the owner's PC with every active source scheduled. Include one stop of at least 2 hours (the process ended and started again, or the PC asleep). No AI call is made.
- [ ] **Step 4: Write `docs/research/step1-intake.md`:** per source, runs, failures, items per day (the first measurement of the "3,000 to 6,000 a day" estimate), duplicates seen again, versions, rejected records; how late items arrive (per source, the share first seen more than 4 days after their publication time); **the arXiv never-seen check**: on three days, the ids that arXiv's own announcement feeds list for two whitelisted archives (`https://rss.arxiv.org/rss/cs` and `https://rss.arxiv.org/rss/eess`, one request each a day, not probed before) compared with the store 24 hours later, with the number and the list of ids that are absent. Only this can show a paper that the 5-day overlap lost; what happened at the stop (one catch-up run per schedule, the windows covered, any coverage gap); embedding throughput on real intake against the 55 ms measured here; database size and growth per day, raw records separately; every source that had to be marked blocked during the connector tasks; requests used against each host budget.
- [ ] **Step 5: Write `step1-summary.md` and `step1-decisions.md`** in the form of step 0's: outcome by task, each decision the measurements forced, every departure from this plan with its cost if wrong, what step 1 did not settle, what is needed from the owner, inputs to the step 2 plan.
- [ ] **Step 6: Commit.** `git add docs server/README.md && git commit -m "Record step 1 verification, the live intake run and decisions"`
- [ ] **Step 7: Ask the owner to review the step.** Step 2's plan is written from the summary, not before it.

---

## Track R — runs beside the phases, blocks nothing

### Task 25: Candidates for the matcher's test set

SBIR was to give the matcher its retrospective test (step 4): hide an award, match the solicitation topic to capabilities built from text older than the award, measure recall@10. Both SBIR endpoints answer 403. This task finds out what can replace them. It writes no product code.

**Files:**
- Create: `docs/research/matcher-testset-candidates.md`

**Criteria, fixed before looking** (a candidate is usable only if it meets all of them):
1. At least 500 pairs of a topic text and an award made under it, from 2018 to 2024.
2. The topic text is specific (a stated technical need, at least 50 words), not an omnibus call.
3. The topic's publication date and the award's date are both given, and the topic is earlier.
4. The award has an abstract.
5. Readable by a script with no key, no login and no bot wall, or as a download the owner fetches once.
6. Nothing in its terms forbids local research use.

- [ ] **Step 1: Research, by Codex** (`codex_task`, kind `research`, difficulty `standard`). Brief: for each of (a) the bulk download files on sbir.gov for awards and for solicitation topics, (b) NIH RePORTER (activity codes R41 to R44, U43, U44, and the link from a project to its funding opportunity), (c) NSF awards (SBIR and STTR programme names, and whether a topic text exists per award), and (d) any better source it finds (for example the DoD SBIR topic archive): the exact URL, format, size (**from a HEAD request; download nothing over 100 MB**), fields, years covered, whether topic and award can be joined and by which key, and the terms of use. Every claim with its URL. Mark what it could not verify.
- [ ] **Step 2: Check the report yourself.** For each candidate that the report calls usable, make one real request with `uv run tnl fetch` (HEAD or the smallest page) and confirm the fields named. A claim that cannot be confirmed is labelled unverified in the document.
- [ ] **Step 3: Write `matcher-testset-candidates.md`:** one table of candidates against the six criteria, each cell "met", "not met" or "unverified" with its evidence; a recommendation; and, if no candidate meets all six, that statement and what the matcher test would have to become. No candidate is called usable on plausibility.
- [ ] **Step 4: Commit.** `git commit -m "Assess replacements for the SBIR matcher test set"`

If Codex is at its limit or its sandbox has no web access, tell the owner at once and give the task to a normal helper (never Fable).

---

## Track D — working-screen design pass, never blocking

No task of phases A to E waits for this track, and the step 1 gate (Task 24) does not include it. It touches only `docs/design/` and `spikes/working-screens/`.

### Task 26: Brief and reference images

**Files:**
- Create: `docs/design/working-screens-brief.md`, `spikes/working-screens/README.md`, `spikes/working-screens/ref/*`, `spikes/working-screens/index.html` (a contact sheet)

- [ ] **Step 1: Write the brief.** It contains:
  - The owner's requirements of 2026-11-30, word for word from the spec ("Working screens: requirements"): clear visual hierarchy; consistent spacing and layout rhythm; readable, scannable text and tables; balanced density, neither empty nor cramped; clearly separated panels, tables and filters; a refined, premium finish. Information-dense and practical. No decorative animation.
  - The direction: Trace's structure for working screens, Signal Field's dark identity, Diffusion for the landing only. Monochrome with one accent, editorial type, nothing Japanese-themed.
  - What was judged not good enough, named: the three workspace images in `spikes/visual-concepts/ref/` (`a3`, `b3`, `c3`): too crowded, visually heavy, a dense internal tool.
  - The real content the images must show, taken from Tasks 22 and 23: the Inbox columns and filters, the trace panels, the Sources table and its backlog panel, with realistic lengths (a 140-character paper title, eight identifier badges, a 30-row table).
  - The notes in `docs/design/working-screens-notes.md` from Task 22 Step 5, if that file exists.
  - A checklist of six yes-or-no questions, one per requirement, used to check each image before it is shown.
- [ ] **Step 2: Make the reference images with Codex** (`codex_task`, kind `image`, `reference: true`, one image per task). Three directions that differ in layout, not in colour, each as two images: the Inbox and the Trace screen, dark. Six images. Save them to `spikes/working-screens/ref/`.
- [ ] **Step 3: Look at every file yourself** and check it against the brief's checklist. An image that fails a point goes back alone (`fix_of`); images that pass are not regenerated. Record each one with the router tool (`action: "reference"`, status `made`, its path).
- [ ] **Step 4: Build the contact sheet** `index.html` (static, local images only) and write `README.md`: each direction in one paragraph, how each image scores on the six points, and a recommendation that is marked as a judgement.
- [ ] **Step 5: Commit, then show the owner.** `git commit -m "Add the working-screen brief and reference images"`. **Stop here.** The owner judges the images; the verdict is written into `spikes/working-screens/README.md`. Nothing of the visual layer is implemented before that verdict.

If Codex cannot make the images, tell the owner at once and stop this track; never skip the images silently.

### Future design scope (not in this plan)

Listed so that nothing is forgotten; each needs the verdict of Task 26 first:
1. A light variant of the chosen direction, as reference images.
2. A static prototype of one working screen, judged by the owner.
3. The design system: `web/src/design/tokens.css` and the insides of `web/src/design/ui/` rebuilt to the chosen direction. Data views do not change; the boundary test of Task 21 is what makes that true.
4. **The paper labelling page (`tnl label`)** rebuilt in the same design system, with the product's type, spacing and interaction style, without interrupting labelling. Until then `server/src/tnl/data/label.html` is not touched.
5. The Edition landing with Diffusion's ink (the spec's step 6), and how that ink meets the Signal Field palette.
6. Any later tool page.

---

## Order and dependencies

- Phase A in order (1 → 5). Then 6 → 7.
- Task 8 needs Task 7. Tasks 9, 11, 12 and 14 need Task 8 (it creates `test_privacy.py`). Task 13 needs Tasks 8 and 10 (`html_to_text`). They touch separate files, except `connectors/__init__.py`, `sources.toml` and `test_privacy.py`: one worker at a time edits those three.
- Tasks 15 → 16 → 17 need Task 7; Task 18 needs Tasks 2 and 4 (`runtime.py`).
- Tasks 19 → 20 → 21 → 22 → 23. Task 24 last.
- Tasks 25 and 26 can start at any time.

Who does what, under the standing rules: the lead writes Tasks 3, 4 and 7 itself (a mistake there is a silent loss) and reviews everything; connector tasks 8 to 14 suit Sonnet helpers, one at a time on the shared files; an independent whole-branch review by Codex before Task 24, as in step 0; research (Task 25) and images (Task 26) go to Codex.

## After this plan

`docs/research/step1-summary.md` is the input to the step 2 plan (Discovery Lab). Step 2 starts with what step 1 leaves ready for it: batch records, the governor, traces, the missed log, and measured daily volume.
