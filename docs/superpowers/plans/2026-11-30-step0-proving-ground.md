# Step 0 — Proving Ground Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prove on this machine that the foundations the v2 design depends on actually work, and measure what the design could only estimate: storage and vector search, local embeddings, every AI backend's real cost and failure behaviour, which source endpoints are reachable, and whether the ink visual direction is what the owner wants.

**Architecture:** A new `server/` Python package `tnl` with three small, tested modules (`smoke`, `llm`, `probe`) behind one CLI, plus a throwaway `spikes/` folder for the visual prototype. Every task ends in a written report under `docs/research/` that later plans read. Nothing here is product UI or pipeline code.

**Tech Stack:** Python 3.13, `uv`, pytest + pytest-asyncio, Ruff, mypy, HTTPX, `sqlite-vec`, FastEmbed, jsonschema, Ollama HTTP API, the `claude`, `codex` and `agy` CLIs as subprocesses.

**Spec:** `docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md`

## Global Constraints

- Python 3.13; dependency and run management with `uv` only. No Docker, Redis, Celery or Postgres.
- No pay-per-token API billing. AI calls go to Ollama on `http://127.0.0.1:11434` or to the installed `claude`, `codex`, `agy` CLIs using their existing sign-in. Never pass an API key, never use `claude --bare` (it cannot use the subscription login), never enable paid overage.
- Never put the owner's name, email or project name in any outbound request. User-Agent for all HTTP: `tnl/0.1`. Endpoints that require a contact address are recorded as `needs-contact` and not called.
- Windows 11 is the target; code must also run on Linux. CLIs installed through npm are `.cmd` shims on Windows.
- All subprocess prompts go through stdin as UTF-8. Never on the command line.
- Do not download a model or any file over 100 MB without asking the owner first. Use models already listed by `ollama list`.
- Subscription CLI calls are metered. Each task states how many real calls it may make; do not exceed it.
- Old code in `Backend/` and `Frontend/` is read-only in this step.
- Reports are plain Markdown under `docs/research/`; raw captures go under `server/var/` which is git-ignored.

## Review Focus

1. A CLI is missing or not signed in → the backend raises `LLMUnavailableError` with the command name; the E0 run continues with the other backends and reports it. (Task 3)
2. CLI stdout carries text around the JSON (warnings, ANSI codes, a banner) → the parser still extracts the result or raises `LLMOutputError`; it never returns partial data. (Task 3)
3. A usage-limit message in a wording the parser has not seen → `LLMLimitError` with `reset_at=None`, never a generic crash or a retry. (Task 3)
4. A prompt with non-ASCII characters and more than 32,000 characters on Windows → delivered intact through stdin. (Task 3)
5. A source endpoint that hangs, redirects forever or streams a huge body → the probe stops at its timeout or byte cap and records the reason. (Task 5)

---

### Task 1: Server project scaffold

**Files:**
- Create: `server/pyproject.toml`, `server/src/tnl/__init__.py`, `server/src/tnl/cli.py`, `server/tests/__init__.py`, `server/tests/test_cli.py`, `server/.gitignore`, `server/README.md`

**Interfaces:**
- Produces: console script `tnl` (entry point `tnl.cli:main`) with subcommands registered by later tasks through `tnl.cli.register(name: str, help: str, handler: Callable[[argparse.Namespace], int]) -> None`. `main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Create the project.** `server/pyproject.toml` with project name `tnl`, `requires-python = ">=3.13"`, `src` layout, script `tnl = "tnl.cli:main"`, runtime deps `httpx`, `jsonschema`, `sqlite-vec`, `fastembed`; dev group `pytest`, `pytest-asyncio`, `ruff`, `mypy`. pytest: `asyncio_mode = "auto"`, `testpaths = ["tests"]`. Ruff line length 100. mypy `strict = true` for `src/tnl`. `server/.gitignore`: `var/`, `.venv/`, `__pycache__/`, `.mypy_cache/`, `.ruff_cache/`.

- [ ] **Step 2: Write the failing test** in `server/tests/test_cli.py`:

```python
from tnl import cli

def test_no_args_prints_help_and_returns_2(capsys):
    assert cli.main([]) == 2
    assert "usage: tnl" in capsys.readouterr().err

def test_registered_subcommand_runs(capsys):
    cli.register("ping", "test command", lambda ns: 7)
    assert cli.main(["ping"]) == 7

def test_unknown_subcommand_returns_2():
    assert cli.main(["nope"]) == 2
```

- [ ] **Step 3: Run it.** `cd server && uv run pytest tests/test_cli.py -v` → FAIL (module has no `main`).

- [ ] **Step 4: Implement `main` and `register` in `server/src/tnl/cli.py`** with `argparse` subparsers; unknown or missing subcommand prints usage to stderr and returns 2 without raising `SystemExit`.

- [ ] **Step 5: Verify.** `uv run pytest -v` → 3 passed. `uv run ruff check . && uv run mypy` → clean. `uv run tnl` → usage text, exit code 2.

- [ ] **Step 6: Commit.** `git add server && git commit -m "Scaffold tnl server package and CLI"`

---

### Task 2: Storage and embedding smoke test

**Files:**
- Create: `server/src/tnl/smoke.py`, `server/tests/test_smoke.py`
- Modify: `server/src/tnl/cli.py` (register `smoke`)
- Create (output): `docs/research/step0-smoke.md`

**Interfaces:**
- Produces: `run_smoke(db_path: Path) -> SmokeReport`, where `SmokeReport` is a frozen dataclass with fields `python: str`, `sqlite_version: str`, `wal: bool`, `fts5: bool`, `vec_loaded: bool`, `vec_version: str | None`, `vec_knn_ok: bool`, `embed_model: str`, `embed_dim: int | None`, `embed_ms_per_text: float | None`, `errors: list[str]`. `SmokeReport.ok` is true when `fts5`, `wal` and `embed_dim == 384` hold and (`vec_knn_ok` or the NumPy fallback check passed, recorded as `numpy_knn_ok: bool`).
- CLI: `tnl smoke [--db PATH]` prints the report as JSON and returns 0 when `ok`, else 1.

- [ ] **Step 1: Write the failing tests** in `server/tests/test_smoke.py` (file-backed temp database via `tmp_path`, never `:memory:`):

```python
def test_sqlite_has_wal_and_fts5(tmp_path):
    r = run_smoke(tmp_path / "s.db")
    assert r.wal is True and r.fts5 is True

def test_fts5_ranks_title_match_first(tmp_path):
    hits = fts_probe(tmp_path / "f.db",
                     docs=[("a", "energy harvesting sensor"), ("b", "cooking pasta")],
                     query="sensor")
    assert hits[0] == "a"

def test_knn_returns_nearest_vector(tmp_path):
    ids = knn_probe(tmp_path / "v.db",
                    vectors={"x": [1.0, 0.0, 0.0], "y": [0.0, 1.0, 0.0]},
                    query=[0.9, 0.1, 0.0], k=1)
    assert ids == ["x"]

def test_embedding_dimension_is_384(tmp_path):
    r = run_smoke(tmp_path / "s.db")
    assert r.embed_dim == 384

def test_failure_is_reported_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(smoke, "_load_vec", lambda conn: (_ for _ in ()).throw(RuntimeError("no ext")))
    r = run_smoke(tmp_path / "s.db")
    assert r.vec_loaded is False and "no ext" in " ".join(r.errors)
    assert r.numpy_knn_ok is True
```

- [ ] **Step 2: Run.** `uv run pytest tests/test_smoke.py -v` → FAIL (names undefined).

- [ ] **Step 3: Implement in `server/src/tnl/smoke.py`:** `fts_probe(db_path, docs, query) -> list[str]` (external FTS5 table, BM25 ascending); `knn_probe(db_path, vectors, query, k) -> list[str]` using `sqlite-vec` loaded per connection with extension loading disabled again afterwards, and falling back to a NumPy cosine scan when `_load_vec` raises; `run_smoke(db_path)`. Pragmas: `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`. Embedding model `BAAI/bge-small-en-v1.5` through FastEmbed; time 20 short texts for `embed_ms_per_text`. Every check is wrapped so an exception becomes an entry in `errors`.

- [ ] **Step 4: Verify.** `uv run pytest tests/test_smoke.py -v` → 5 passed. The first run downloads the embedding model (about 67 MB, under the 100 MB rule).

- [ ] **Step 5: Run for real and write the report.** `uv run tnl smoke > var/smoke.json`. Write `docs/research/step0-smoke.md`: the JSON, the linked SQLite version compared against 3.51.3 (the WAL-reset fix), and one decision line: **vector search = sqlite-vec** or **vector search = NumPy fallback**, with the reason.

- [ ] **Step 6: Commit.** `git add server docs/research/step0-smoke.md && git commit -m "Add storage and embedding smoke test with report"`

---

### Task 3: AI backend adapters

**Files:**
- Create: `server/src/tnl/llm/__init__.py`, `base.py`, `proc.py`, `ollama.py`, `claude_cli.py`, `codex_cli.py`, `agy_cli.py`
- Create: `server/tests/llm/__init__.py`, `test_proc.py`, `test_ollama.py`, `test_claude_cli.py`, `test_codex_cli.py`, `test_agy_cli.py`, `fixtures/` (captured real outputs)

**Interfaces:**
- Produces, in `tnl.llm.base`:

```python
@dataclass(frozen=True)
class LLMResult:
    data: Any                 # parsed JSON, validated against the schema
    backend: str              # "ollama" | "claude" | "codex" | "agy"
    model: str
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    raw: str

class LLMError(Exception): ...
class LLMUnavailableError(LLMError): ...   # CLI missing, not signed in, server down
class LLMOutputError(LLMError): ...        # no JSON, or JSON fails the schema
class LLMTimeoutError(LLMError): ...
class LLMLimitError(LLMError):
    reset_at: datetime | None

class LLMBackend(Protocol):
    name: str
    async def complete_json(self, *, system: str, prompt: str, schema: dict[str, Any],
                            model: str | None = None, timeout_s: float = 300.0) -> LLMResult: ...
```

- In `tnl.llm.proc`: `@dataclass(frozen=True) class ProcResult: returncode: int; stdout: str; stderr: str` and `async def run_cli(argv: list[str], stdin_text: str, timeout_s: float, cwd: Path | None = None) -> ProcResult`. `Runner = Callable[..., Awaitable[ProcResult]]`; every CLI backend takes `runner: Runner = run_cli` in its constructor so tests inject a fake.
- `extract_json(text: str) -> Any` in `base.py`: strips ANSI codes, accepts raw JSON, a fenced block, or the outermost `{...}`/`[...]` span; raises `LLMOutputError` otherwise.
- `parse_reset_time(text: str, now: datetime) -> datetime | None` in `base.py`.
- Classes: `OllamaBackend(base_url="http://127.0.0.1:11434", default_model: str)`, `ClaudeCLIBackend(runner=run_cli)`, `CodexCLIBackend(runner=run_cli)`, `AgyCLIBackend(runner=run_cli)`.

**Real-call budget for this task:** 1 call per CLI to capture its real output shape (3 total), plus Ollama freely.

- [ ] **Step 1: Capture real output shapes before writing parsers.** For each CLI run one trivial schema-constrained call by hand and save stdout, stderr and exit code under `server/tests/llm/fixtures/`:
  - `claude -p --output-format json --json-schema '{"type":"object","properties":{"ok":{"type":"boolean"}},"required":["ok"]}' --tools "" --no-session-persistence --system-prompt "Reply with JSON only."` with the prompt `Return {"ok": true}` on stdin → `claude_ok.json`
  - `codex exec --json --output-schema SCHEMA_FILE --sandbox read-only --ephemeral --skip-git-repo-check -C TMPDIR -o OUT_FILE -` with the same prompt on stdin → `codex_ok.jsonl` and `codex_ok_last.txt`. If Codex reports its usage limit, save that output as `codex_limit.txt` instead; it is a required fixture either way (the text observed on 2026-11-29 was: `You've hit your usage limit. … try again at Nov 30th, 2026 3:38 AM.`).
  - `agy -p --output-format json --json-schema SCHEMA` → `agy_ok.json`. Check `agy -p --help` first for how the prompt is passed (argument or stdin); record the answer in the fixture folder's `README.md`.
  Record in that `README.md`, for each CLI: the exact argv that worked, where the structured result sits in the output, and which fields carry token usage or cost.

- [ ] **Step 2: Write failing tests for `proc.run_cli`** (`test_proc.py`), using `sys.executable` as the child so no real CLI is needed:

```python
async def test_stdin_roundtrip_is_utf8_and_long():
    text = "ünïcödé µW 測試 " * 4000          # > 32,000 chars
    r = await run_cli([sys.executable, "-c", "import sys; sys.stdout.reconfigure(encoding='utf-8'); sys.stdout.write(sys.stdin.buffer.read().decode('utf-8'))"], text, 30)
    assert r.returncode == 0 and r.stdout == text

async def test_timeout_raises_and_kills_child():
    with pytest.raises(LLMTimeoutError):
        await run_cli([sys.executable, "-c", "import time; time.sleep(30)"], "", 0.5)

async def test_missing_executable_raises_unavailable():
    with pytest.raises(LLMUnavailableError) as e:
        await run_cli(["definitely-not-a-real-cli"], "", 5)
    assert "definitely-not-a-real-cli" in str(e.value)

def test_cmd_shim_is_wrapped_on_windows(monkeypatch):
    monkeypatch.setattr(proc.shutil, "which", lambda n: r"C:\x\codex.cmd")
    monkeypatch.setattr(proc.sys, "platform", "win32")
    assert proc.resolve_argv(["codex", "exec"])[:2] == ["cmd", "/c"]
```

- [ ] **Step 3: Implement `tnl/llm/proc.py`.** `resolve_argv(argv) -> list[str]` resolves `argv[0]` with `shutil.which`; a `.cmd`/`.bat` target on Windows is prefixed with `cmd /c`. `run_cli` uses `asyncio.create_subprocess_exec`, writes stdin as UTF-8 bytes, decodes stdout/stderr as UTF-8 with `errors="replace"`, and on timeout kills the process tree before raising. Run `uv run pytest tests/llm/test_proc.py -v` → 4 passed.

- [ ] **Step 4: Write failing tests for `extract_json` and `parse_reset_time`** in `test_proc.py`:

```python
def test_extract_json_ignores_ansi_and_banner():
    assert extract_json('\x1b[33mwarn\x1b[0m\nnote\n{"ok": true}\n') == {"ok": True}

def test_extract_json_raises_on_prose():
    with pytest.raises(LLMOutputError):
        extract_json("I could not do that.")

def test_parse_reset_time_codex_wording():
    now = datetime(2026, 11, 29, 23, 21)
    got = parse_reset_time("You've hit your usage limit. Upgrade to Pro ... or try again at Nov 30th, 2026 3:38 AM.", now)
    assert got == datetime(2026, 11, 30, 3, 38)

def test_parse_reset_time_unknown_wording_is_none():
    assert parse_reset_time("limit reached, come back later", datetime(2026, 1, 1)) is None
```

- [ ] **Step 5: Implement both in `base.py`; run** → pass.

- [ ] **Step 6: Write failing tests per CLI backend** (`test_claude_cli.py`, `test_codex_cli.py`, `test_agy_cli.py`), each with a fake runner returning the captured fixture. For every backend assert:

```python
async def test_ok_fixture_parses_to_result():
    r = await backend.complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True} and r.backend == NAME and r.latency_s >= 0

async def test_prompt_goes_to_stdin_not_argv():
    await backend.complete_json(system="s", prompt="SECRET-PROMPT", schema=SCHEMA)
    assert "SECRET-PROMPT" not in " ".join(fake.argv) and "SECRET-PROMPT" in fake.stdin

async def test_schema_violation_raises_output_error():   # fixture edited to {"ok": "yes"}
    with pytest.raises(LLMOutputError): ...

async def test_limit_text_raises_limit_error():
    with pytest.raises(LLMLimitError): ...

async def test_unknown_limit_wording_has_no_reset_time():
    # stderr: "usage limit exceeded" with no time
    assert err.value.reset_at is None

async def test_nonzero_exit_without_limit_raises_unavailable(): ...
```

  Plus, for Claude only: `test_argv_never_contains_bare` (asserts `"--bare"` is absent and `--tools` is followed by `""`). For Codex only: `test_runs_read_only_and_ephemeral` (asserts `--sandbox read-only`, `--ephemeral`, `--skip-git-repo-check` present and `-C` points inside a temp directory).

- [ ] **Step 7: Implement the three CLI backends** using the argv recorded in Step 1. Each: builds argv, calls the runner with the prompt on stdin, detects limit text in stdout+stderr (case-insensitive `usage limit`, `rate limit`, `quota`) before anything else, extracts the structured result from the location recorded in the fixture README, validates with `jsonschema`, fills token fields when the output carries them (else `None`). Codex writes the schema to a temp file and reads the final message from its `-o` file.

- [ ] **Step 8: Write failing tests for `OllamaBackend`** (`test_ollama.py`) with `httpx.MockTransport`:

```python
async def test_posts_schema_as_format_and_parses_content():
    # handler asserts body["format"] == SCHEMA, body["stream"] is False, body["model"] == "m"
    # returns {"message": {"content": "{\"ok\": true}"}, "prompt_eval_count": 12, "eval_count": 5}
    r = await backend.complete_json(system="s", prompt="p", schema=SCHEMA, model="m")
    assert r.data == {"ok": True} and r.input_tokens == 12 and r.output_tokens == 5

async def test_connection_refused_raises_unavailable(): ...
async def test_content_failing_schema_raises_output_error(): ...
```

- [ ] **Step 9: Implement `OllamaBackend`** against `POST /api/chat` with `messages=[system, user]`, `format=schema`, `stream=false`, `options={"temperature": 0}`; constructor accepts `transport: httpx.AsyncBaseTransport | None = None` for tests.

- [ ] **Step 10: Verify.** `uv run pytest tests/llm -v` → all pass; `uv run ruff check . && uv run mypy` → clean.

- [ ] **Step 11: Commit.** `git add server && git commit -m "Add LLM backend interface with Ollama, Claude, Codex and Antigravity adapters"`

---

### Task 4: E0 — measure every backend

**Files:**
- Create: `server/src/tnl/e0.py`, `server/tests/test_e0.py`, `server/tests/data/e0_items.json`
- Modify: `server/src/tnl/cli.py` (register `e0`)
- Create (output): `docs/research/e0-backends.md`

**Interfaces:**
- Consumes: `LLMBackend`, `LLMResult`, the four error classes, and the four backend classes from Task 3.
- Produces: `SCREEN_SCHEMA: dict` and `SCREEN_SYSTEM: str` (the first version of the screen-all prompt; later plans import them from here), `async def run_e0(backends: list[LLMBackend], items: list[dict], batch_sizes: list[int]) -> list[E0Row]`, and `E0Row` (frozen dataclass: `backend, model, batch_size, ok: bool, error_kind: str | None, latency_s: float | None, input_tokens: int | None, output_tokens: int | None, items_returned: int, ids_match: bool`).
- CLI: `tnl e0 [--backends ollama,claude,codex,agy] [--ollama-models a,b] [--batch 10]` writes `server/var/e0/<timestamp>.json` and prints a table.

**Real-call budget:** Claude 2 calls, Codex 2 calls, Antigravity 1 call (10-item batch each; the second Claude and Codex call repeats the batch with shuffled order). Ollama: unlimited.

- [ ] **Step 1: Build the item file.** Fetch 10 real abstracts from the public arXiv API (`http://export.arxiv.org/api/query`, one request, 3-second politeness, User-Agent `tnl/0.1`) across at least 4 categories (include `cs.AR`, `eess.SP`, `cs.LG`, `cond-mat.mtrl-sci`), published in the last 14 days. Save `[{ "id", "title", "abstract", "category", "published" }]` to `server/tests/data/e0_items.json`.

- [ ] **Step 2: Define the screen contract in `e0.py`.** `SCREEN_SCHEMA`: an object with `results`, an array of `{ id: string, verdict: "yes"|"maybe"|"no", claim: { task: string|null, metric: string|null, claimed_delta: string|null, hardware_class: string|null, evidence_type: "measured"|"simulated"|"theoretical"|"unknown" } }`, all required, no extra properties. `SCREEN_SYSTEM`: instructs the model that an item is relevant when it removes a practical constraint (large drop in energy, memory, compute, cost or latency; something newly possible on cheap hardware; a component or process newly available), to answer `maybe` when unsure, to copy the paper's own stated comparison into `claimed_delta` verbatim and never invent numbers, and to return one result per input id.

- [ ] **Step 3: Write failing tests** in `test_e0.py` with fake backends:

```python
async def test_row_per_backend_and_batch_size(): ...            # 2 fakes x [1, 10] -> 4 rows
async def test_missing_id_marks_ids_match_false(): ...          # fake drops one id
async def test_limit_error_becomes_row_and_run_continues():     # first fake raises LLMLimitError
    rows = await run_e0([limited, healthy], ITEMS, [10])
    assert rows[0].ok is False and rows[0].error_kind == "limit" and rows[1].ok is True
async def test_unavailable_backend_is_reported_not_raised(): ...
```

- [ ] **Step 4: Implement `run_e0`** (batches the items, shuffles within a batch with a fixed seed, maps each error class to `error_kind` `limit|unavailable|output|timeout`). Run tests → pass.

- [ ] **Step 5: Run it for real.** `ollama list` first; run every installed chat model that fits in 16 GB at batch sizes 1 and 10. If no suitable model is installed, stop and ask the owner which to pull. Then run the CLI backends within the call budget.

- [ ] **Step 6: Write `docs/research/e0-backends.md`:** one table (backend, model, batch size, success, schema-valid, latency, tokens in/out, any cost field the CLI reported, error text seen); agreement between backends on the 10 verdicts; whether batch 10 returned every id; the exact limit-error texts encountered; and a **proposed daily budget** per backend with the arithmetic (calls/day × measured tokens), plus an estimate of local screen-all time for 5,000 items/day from the measured Ollama latency.

- [ ] **Step 7: Commit.** `git add server docs/research/e0-backends.md && git commit -m "Add E0 backend measurement harness and results"`

---

### Task 5: Source endpoint probes

**Files:**
- Create: `server/src/tnl/probe.py`, `server/src/tnl/data/probe_targets.toml`, `server/tests/test_probe.py`
- Modify: `server/src/tnl/cli.py` (register `probe`)
- Create (output): `docs/research/source-probes.md`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class ProbeTarget: key: str; kind: str ("technology"|"problem"|"linking"|"attention"); url: str; method: str = "GET"; expect: str ("json"|"xml"|"atom"|"gzip"|"html"); needs: str | None ("key"|"contact"|None); note: str = ""`, `@dataclass(frozen=True) class ProbeResult: key: str; status: str ("ok"|"http_error"|"timeout"|"too_large"|"redirect_loop"|"wrong_type"|"skipped"); http_status: int | None; content_type: str | None; bytes_read: int; sample_count: int | None; elapsed_s: float; detail: str`, `load_targets(path: Path) -> list[ProbeTarget]`, `async def probe(target: ProbeTarget, client: httpx.AsyncClient, max_bytes: int = 2_000_000, timeout_s: float = 20.0) -> ProbeResult`.
- CLI: `tnl probe [--only KEY,...]` writes `server/var/probes/<timestamp>.json` and prints a table.

- [ ] **Step 1: Write `probe_targets.toml`** with one entry per source named in the spec's "Starting technology sources" and "Problem and demand intake" lists, using the smallest valid request for each (one page, smallest page size). Mark `needs = "key"` for OpenAlex paging, SAM.gov, regulations.gov, USPTO ODP, EPO OPS, Nexar, GitHub authenticated REST; mark `needs = "contact"` for Crossref polite pool and SEC EDGAR. Targets with `needs` set are skipped, not called.

- [ ] **Step 2: Write failing tests** in `test_probe.py` with `httpx.MockTransport`:

```python
async def test_json_ok_counts_top_level_items(): ...          # {"results": [1,2,3]} -> status "ok", sample_count 3
async def test_http_403_is_http_error_with_status(): ...
async def test_slow_endpoint_times_out():                      # handler sleeps past timeout_s=0.2
    assert (await probe(t, client, timeout_s=0.2)).status == "timeout"
async def test_body_over_cap_stops_reading():                  # 5 MB stream, max_bytes=1000
    r = await probe(t, client, max_bytes=1000)
    assert r.status == "too_large" and r.bytes_read <= 1000 + 65536
async def test_redirect_loop_is_reported(): ...
async def test_html_when_json_expected_is_wrong_type(): ...
async def test_target_needing_key_is_skipped_without_request(): ...   # handler fails the test if called
def test_user_agent_is_generic(): ...                          # client header == "tnl/0.1"
def test_every_target_in_file_loads_and_has_unique_key(): ...
```

- [ ] **Step 3: Implement `probe.py`.** Streamed read with the byte cap, `follow_redirects=True` with `max_redirects=5`, per-host politeness of 3 seconds between requests, one request per target, no retries. Run tests → pass.

- [ ] **Step 4: Run for real.** `uv run tnl probe`.

- [ ] **Step 5: Write `docs/research/source-probes.md`:** the result table; for each failing or skipped source the next action (get a free key, needs contact address from the owner, build a scraper, drop); and the **step 1 connector shortlist**: sources that returned `ok` with no key, in build order.

- [ ] **Step 6: Commit.** `git add server docs/research/source-probes.md && git commit -m "Add source endpoint probes and results"`

---

### Task 6: Old-database forensics (only if the owner starts Docker Desktop)

**Files:**
- Create (output): `docs/research/old-system-forensics.md`

- [ ] **Step 1: Check.** `docker ps` — if the daemon is not running, write the report with the single line "Not run: Docker was not available" and skip to Step 4. Do not start Docker Desktop yourself.

- [ ] **Step 2: Start only the old database, read-only use.** `docker compose up -d postgres` in the repo root. Run nothing that writes.

- [ ] **Step 3: Collect** with `docker exec theNewLayer_postgres psql -U <user> -d <db> -c "<query>"` (user and database names come from `docker-compose.yaml` defaults or the container's environment; do not print `.env`): row counts for `articles`, `sources`, `trends`, `startup_ideas`, `scrape_jobs`; articles by `is_classified`; classified articles with a null `embedding`; histogram of `novelty_score` and `commercial_potential`; number of trends and their article-count distribution; `scrape_jobs` by status; top 10 sources by article count; min and max `scraped_at`. Then `docker compose stop postgres`.

- [ ] **Step 4: Write the report:** each hypothesis from the spec's audit section marked *confirmed*, *refuted* or *not testable*, with the numbers.

- [ ] **Step 5: Commit.** `git add docs/research/old-system-forensics.md && git commit -m "Record forensics of the v1 database"`

---

### Task 7: Visual direction spike (throwaway)

**Files:**
- Create: `spikes/edition-cover/index.html`, `spikes/edition-cover/README.md`, `spikes/edition-cover/ref/` (reference images)

Everything under `spikes/` is throwaway and is not imported by product code.

- [ ] **Step 1: Reference images.** Three Codex image tasks (`codex_task`, kind `image`, `reference: true`), one image each, saved to `spikes/edition-cover/ref/`: (a) the Edition cover on desktop — washi paper ground, heavy sumi brush strokes sweeping behind an oversized editorial headline, one vermilion seal accent, a dated masthead, three story slots; (b) the same cover half-scrolled, strokes further drawn, first story spread visible; (c) a dense list screen with ink used only as small marks, showing how quiet the reading surface stays. Look at every file. Record each with the router tool (`action: "reference"`, status `made`, path). If Codex cannot make them, tell the owner at once and stop this task.

- [ ] **Step 2: Build the prototype** as one self-contained `index.html` with static sample content: a cover section whose brush strokes are revealed by scroll position through `animation-timeline: scroll()` on SVG masks; one WebGL noise-threshold ink reveal on the cover only; three story spreads; a short dense list section with no ink motion. Native scrolling. Includes: `@supports` fallback to finished stills, `prefers-reduced-motion` handling, a calm-mode toggle, and a dark theme with paper-coloured ink. No external requests except fonts bundled locally or system fonts.

- [ ] **Step 3: Verify in the browser pane.** Open the file, scroll top to bottom at desktop width and at 375 px. Check: strokes track the scroll position in both directions; text stays readable over ink at every scroll offset; reduced-motion shows the finished stills; calm mode shortens the cover; dark theme ink is visible. Record frame behaviour observed while scrolling the cover (smooth or not) in the README; label it as an observation, not a benchmark.

- [ ] **Step 4: Show the owner** the three reference images and the running prototype. Record their verdict and requested changes in `spikes/edition-cover/README.md`. The design system is not started until they accept a direction.

- [ ] **Step 5: Commit.** `git add spikes && git commit -m "Add Edition cover visual spike and reference images"`

---

## After this plan

Write `docs/research/step0-summary.md`: what passed, what failed, every decision the measurements forced (vector backend, local model shortlist, daily budgets, connector shortlist, visual direction). The plans for step 1 (spine and intake) and step 2 (Discovery Lab) are written from that summary, not before it.
