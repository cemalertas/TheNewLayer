# Step 0 — Proving ground: summary

Date: 2026-11-30. Branch `v2`. This page lists what step 0 measured, what each measurement decides, and what is still open. The plans for step 1 (spine and intake) and step 2 (Discovery Lab) are written from this page.

## Outcome by task

| Task | Result | Report |
|---|---|---|
| 1. Server scaffold | Done. `uv run tnl <command>`; ruff, mypy strict, pytest clean | — |
| 2. Storage and embedding smoke test | Passed on this PC | [step0-smoke.md](step0-smoke.md) |
| 3. AI backend adapters | Done for Ollama, Claude CLI, Codex CLI, Antigravity. Each tested against its real captured output | `server/tests/llm/fixtures/README.md` |
| 4. Backend measurements and local model benchmark | Done. 31 benchmark runs, 10 local models | [e0-backends.md](e0-backends.md), [local-model-benchmark.md](local-model-benchmark.md) |
| 5. Source endpoint probes | Done. 25 of 32 sources usable, 1 answers with no records, 6 blocked | [source-probes.md](source-probes.md) |
| 6. Old database forensics | Done, read-only. Nothing in the old volume was changed | [old-system-forensics.md](old-system-forensics.md) |
| 7. Visual spike | Built and checked in the browser. **Your verdict is pending** | `spikes/edition-cover/README.md` |

Test suite at the end of step 0: 157 passed. Lint and type check clean. An independent review of the whole branch by Codex found 5 critical and 12 important issues; the fixes and the calls I made on the rest are listed in the hand-over message.

## Decisions the measurements forced

### Storage
- **SQLite with WAL, FTS5 and `sqlite-vec`** all work here. Embedding with `bge-small-en-v1.5` took 2.67 ms per text.
- **The Python build must change before step 1 stores real data.** The installed uv-managed CPython 3.13.5 links SQLite 3.49.1. SQLite documents a WAL corruption bug in every version from 3.7.0 to 3.51.2, fixed in 3.51.3 (backports 3.44.6 and 3.50.7). It needs two connections, in threads or processes, with a checkpoint on one overlapping a commit on another. That is the planned design: one process, several connections. Astral's Python builds from 2026-11-24 (CPython 3.13.18) bundle SQLite 3.54.1.
  - Source: a Codex research task that quotes sqlite.org and the build manifests. I did not open those pages myself.
  - **Step 1, first task:** move to a Python build with SQLite ≥ 3.51.3, and make start-up refuse to open the database in WAL mode on an affected version.

### AI backends
- **Local models carry all bulk work.** Gemma 4 12B screens at 0.6–0.9 s per item; 5,000 items take 50–72 minutes.
- **Codex** works but is slow: 244 s for one 10-item call. Starting cap: 50 items a day.
- **Claude CLI** works, but ran Fable when Sonnet was requested, and reports a cost per call (0.278 for one 10-item screen). **No Claude call is scheduled** until the model can be pinned and it is clear whether that cost is charged. One possible cause, not verified: both test calls were started from inside a Claude desktop session and inherited its environment variables.
- **Antigravity** stays on-demand. 113 s per call, and long reports were lost twice.
- **The deep pass (30–60 items a day) has no confirmed carrier.** Options: Claude once unblocked, Codex at lower volume, a larger local model, or pull mode from an interactive session.

### Local model shortlist
- **Screen: Gemma 4 12B.** Second reader: **Qwen 3.5 9B.** Batch 10, one required answer per id, reasoning off.
- **LFM3-1.7B: rejected for this task**, alone and as a first pass. 55–61 of 80 positives; up to half of the quiet ones missed.
- **No hybrid beat Gemma alone** beyond the noise of the test.
- **One decision in ten flips** when the same item is screened beside different neighbours. Rejects must be re-screened in new batches, and the trace must record the batch.
- **The screen keeps 31–40% of recent papers.** It is a coarse cut. It cannot produce the daily shortlist by itself.

### Sources
- **Usable (25):** see the probe report for the list and response sizes.
- **Answers, but with no records (1):** EU funding calls. The request format was guessed and needs reading from its documentation.
- **Blocked (6):** OpenReview (403), SBIR awards and SBIR solicitations (403), FCC equipment filings (403), DBLP (202, no data), EUR-Lex (202, no data).
- **bioRxiv** needs a date range in the request; the short form returns an error message with HTTP 200.
- **SBIR being blocked removes two things from the design:** a problem source, and the retrospective test set for the matcher. Step 4 needs another test set. Candidates to check in step 1: the SBIR bulk download files, NIH RePORTER, NSF awards.

### Old system
- 53,244 articles, 50,633 of them from one arXiv backfill. 980 of the 2,611 other articles were never classified.
- 13 trends, all detected on one day. For 12 of them the heat score equals log2(n + 1): the backfilled papers had no novelty score and the code treated that as 1. The top trend was three articles from one source.
- This confirms the audit's reading from the code: the old detector ranked by coverage, and its one quality input was missing for 95% of the data.
- The pure functions for clustering and heat are still the old-system baseline for step 2.

### Visual direction
- Three reference images and one working prototype exist. Scroll position draws the brush strokes in both directions; calm mode, dark theme and a 375 px layout work.
- Smoothness was not measured. Reduced motion and a browser without scroll timelines were not run.

## Against the plan's checks

| Check | Status |
|---|---|
| Smoke script output | Done. A second run on the same file now gives the same result (fixed after review) |
| A saved result per AI backend with schema-valid JSON, time and usage | Done for all four |
| Probe table of sources | Done |
| Prototype judged by the owner | **Open** |
| Daily budgets set from E0 | Starting caps proposed; Codex allowance per call and Claude billing not measured |

## What step 0 did not settle

1. **Does discovery work?** Not answered, by design. The benchmark removed bad options on an easy set. The real test is step 2: a point-in-time benchmark with real low-attention positives, then four weeks of shadow mode with your labels.
2. **Precision and misses on real new papers.** No labels exist. Labelling 60 recent papers (30 kept, 30 rejected by Gemma) takes about 30 minutes and gives the first estimate.
3. **A stricter prompt.** Only the inclusion-biased prompt was tested.
4. **Whether the extracted claim is the right one** (experiment E5). Only word-for-word copying was checked.
5. **The Claude model and billing questions.**

## Needed from you

- **A verdict on the visual direction.** Open `spikes/edition-cover/index.html`, scroll it, and compare with the three images in `spikes/edition-cover/ref/`.
- **The Claude usage page:** did the two test calls (reported 0.084 and 0.278) draw from a paid balance?
- **Optional free keys** that would unblock or widen sources: GitHub token, OpenAlex, SAM.gov, regulations.gov, USPTO ODP, EPO OPS, Nexar. A contact address is needed before OpenAlex, Crossref and SEC are called.
- **Which downloaded models to delete.** They take about 72 GB; only Gemma, Qwen and `qwen3:0.6b` are needed.

## Inputs to the next plans

**Step 1 (spine and intake)**
- First: Python build with a fixed SQLite, and the start-up version guard.
- Connectors start from the 25 usable sources. Each connector's test uses the probe's saved response shape.
- The work queue stores batch membership for every screen call.
- Problem connectors: SBIR is out until another route is found; start with SAM.gov, regulations.gov, Federal Register, Stack Exchange, GitHub issues, CPSC, openFDA.
- The governor implements the caps above and stops on any limit error.

**Step 2 (Discovery Lab)**
- Screen-all on Gemma 4 12B; audit and second read on Qwen 3.5 9B.
- The benchmark needs real low-attention positives. Constructed items do not separate models.
- Add a strict-prompt arm and an "all orderings agree" arm as ranking signals.
- The acceptance criteria in the design stand unchanged. The E3 pass-rate target of 15% was not met by any configuration, so the 50-a-day shortlist depends on ranking, which is still untested.
