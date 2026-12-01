# Step 2 — Discovery Lab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Do not start.** The owner's instruction of 2026-12-01: no Step 2 implementation before Step 1 passes its gate. That gate is the 24-hour live run (`docs/research/step1-intake.md`) followed by the intake corrections the owner assigned to step 1 (`docs/research/step1-intake-corrections.md`). Task 1 begins only when both are done and the decisions D1 to D11 below are answered. Each is set out with its alternatives, evidence and risks in `docs/research/step2-open-decisions.md`.

**Goal:** Measure whether discovery works before anything is built on it: a point-in-time benchmark with baselines, the channels C1, C2, C3, C5 and C6 running on live intake in shadow mode for four weeks with the owner's blind labels, and a written report judged against criteria fixed in this plan.

**Architecture:** One daily job, the lab cycle, works through each day's new technology items in phases: features and the rule and retrieval channels (no AI), then the local-model screens in several orderings, then several ranking arms that each write their own list of 50. A stratified sample of each day goes to a blind labelling page; estimators turn the labels into sensitivity, precision and recall with intervals. The benchmark lives in a second SQLite file with the same schema, so the channels without AI and the baselines run on historical days unchanged; the language models are never scored on history.

**Tech Stack:** As step 1 (Python 3.13.18, uv, SQLAlchemy 2.1, Alembic, SQLite 3.53.1, FastEmbed `BAAI/bge-small-en-v1.5`, FastAPI, the web app in `web/`). New: Ollama models `gemma4:12b-it-q4_K_M` (screen) and `qwen3.5:9b-q4_K_M` (second reader), both through `tnl.llm.governor.Governor`. No new Python dependency (NumPy is present).

**Spec:** `docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md` (Discovery subsystem; Evaluation; Build order step 2; Verification step 2; Calls I made). Evidence for the design choices: `docs/research/step2-research.md`. Earlier findings: `docs/research/step0-summary.md`, `local-model-benchmark.md`, `step1-summary.md`, `step1-decisions.md`, `step1-intake.md`, `step1-volume-investigation.md`.

## What I checked before writing this

| Check | Result |
|---|---|
| The code Step 2 builds on | `trace.record_batch` and `record_screen_results` exist and refuse non-members; `SCREEN_PURPOSES = ("screen", "second_read", "audit", "rescreen")`; `Governor.call` caches by prompt and serialises calls per backend; the `ollama` cap is unlimited; `bench_screen.KEYED_SYSTEM` and `keyed_schema` are the prompt and schema the step 0 benchmark used |
| What the screen measured in step 0 | Gemma 4 12B: 78–79 of 80 positives, keeps 35–40% of recent papers, 0.60–0.86 s an item at batch 10; one decision in ten flips with the batch neighbours (`local-model-benchmark.md`) |
| Intake volume | 1,470 to 1,670 distinct items on an ordinary weekday by publication date (1,250 on a US holiday), arXiv about 1,080 of them; the figure by first sight is pending (`step1-volume-investigation.md`). The owner accepted this volume on 2026-12-01: the earlier estimate of 3,000 to 6,000 a day is not a target, and nothing in this plan is sized on it |
| Outside evidence | Three research reports, summarised with sources in `step2-research.md` |
| What 420 labels can show | Simulated: with a true sensitivity of 0.90 the estimate falls between 0.66 and 1.00 (`step2-research.md`, Calculations) |
| GPU time of a shadow day at 1,600 items | About 2 h 10 min (`step2-research.md`, Calculations) |

Not checked: Ollama token log probabilities on this PC; the request shapes of the Hacker News search API and the GitHub stargazers endpoint; how many real low-attention positives exist for 2018–2024. Each task that depends on one starts with a capture or a count.

## Calls I made (correct any of them)

1. **The language models are not scored on the benchmark.** Gemma's training data ends in January 2025, after the held-out years, and Qwen's cutoff is not published. The benchmark tests C1, C2, their combination and the baselines. C3, C5, C6 and the ranking arms are judged on live intake only.
2. **A benchmark day is the whole day.** For every positive, all arXiv papers of the configured categories submitted that day are fetched (about 1,000), in their first versions. "In the first 50 of its day" then means what it says. The spec's "about 10× random items" is the floor, not the design.
3. **Benchmark positives are arXiv papers of the configured categories.** A positive that first appeared elsewhere (a part announcement, a product page, a venue paper never on arXiv) cannot be replayed by date; it goes on a separate coverage list that the report shows beside the recall figures. See D3.
4. **The benchmark is a second database file** (`server/var/bench/benchmark_v1.db`, same migrations). About 200,000 historical items (210 days of about 1,000 papers, an assumption) do not belong in the live Inbox, search or item counts.
5. **C3's second pass is a ranking signal, not a second filter.** The spec's "second pass with a different prompt on anything not a clear no; result is the union" cannot add recall: an item the first pass kept stays kept. The strict prompt therefore runs as a signal, and rejects get their second chance from C5 (another model, a fresh batch) and from two more orderings of the first prompt.
6. **C5 re-reads every reject, not 300, while intake stays under 1,500 rejects a day.** At the measured volume a full second read takes about 15 minutes, less than designing and defending a sample. Above 1,500 rejects it falls back to the spec's stratified 300.
7. **C4 (second look by a subscription CLI) and the deep pass are not built.** The spec's step 2 lists C1, C2, C3, C5, C6. Step 2 product code calls only the `ollama` backend.
8. **Only technology-role items are screened.** Problem-role items (questions, recalls, rules) are demand evidence and attention-role items are meters; the screen's question does not fit them.
9. **Several ranking arms run every day; one is the primary arm, named here.** Nothing published says which method ranks well with a 12B model on this criterion. Running the arms side by side costs GPU minutes; choosing after the fact would cost the estimate its meaning, so the gate reads the primary arm only (rule R7).
10. **C6 is evaluated on live intake only.** Triggers that step 1's data can fire: a new version, a sighting by another source, a new inbound link (a release, a Hacker News story, an IETF draft or a Federal Register document that cites the item). Citations from another field, star velocity and part status need sources that are not active.
11. **The old-system replay clusters within one day on the benchmark, and over a true 7-day window on live intake.** A 7-day window on history would need seven times the pool. This weakens the baseline on the benchmark; the report says so.
12. **Attention baselines get 7 days of attention the system does not have.** On the benchmark, stars and Hacker News points are read up to 7 days after an item appears. This favours the baselines. On live intake there is no star data when a list is built, so the star-rank baseline exists on the benchmark only.
13. **Shadow mode collects more than production needs** (three orderings, two prompts, two models, on everything), so that E2, E3 and the ablations can be computed afterwards from stored verdicts without new runs. The budget criterion is judged for both the shadow configuration and the one recommended at the gate.
14. **No Discovery Lab screen beyond one table.** The spec's Lab screens arrive with step 6. Step 2 adds a blind labelling page, one dashboard table, the unscreened backlog on Sources, and channel and rank lines in the trace.
15. **The `tnl label` page of step 0 is not changed.** Shadow labelling is a page of the web app, because its samples come from the database every day.
16. **The spec's "about 5 random rejects a day shown to you" are inside the 15 labels**: 3 that the second reader kept and 4 drawn at random from what both models rejected.
17. **E2 and E3 run after shadow mode, on its labels.** They need labelled items published after the models' cutoffs, and the 60 labels of step 0 hold too few relevant items to compare configurations.

## Decisions the owner must make before Task 1

Each has a default the plan uses if you say nothing. D1 and D2 change what the gate means. D12 is already decided and is kept in the table for the record.

| # | Decision | Default in this plan | Alternative |
|---|---|---|---|
| D1 | **What "held-out recall at 50 a day ≥ 0.80" is measured on.** The screen cannot be tested on history, so on the benchmark only rules and retrieval can be asked to put a paper in the first 50 of about 1,000. That is a hard target for channels without AI | The literal reading: the system without AI (`no_ai`) at 50 a day. The report also gives its recall at 300 a day | Judge the channels without AI at 300 a day (what they hand to the screen), same thresholds, and judge the list of 50 on live intake by precision and estimated recall |
| D2 | **How "screen sensitivity ≥ 0.90 on your labels" is judged.** 420 labels cannot demonstrate it: the estimate ranges from 0.66 to 1.00 when the truth is 0.90 | Met when the stratified point estimate is ≥ 0.90; the interval, the confirmed misses and this caveat are printed beside it. 15 labels a day | 20 labels a day (range 0.71 to 0.99); or keep auditing after the gate until the lower bound passes a level you set |
| D3 | Benchmark scope | arXiv positives only; others on a coverage list, reported, outside the recall denominators | Count unreplayable positives as misses |
| D4 | A discipline with fewer than 5 held-out positives | Reported, not judged against "no discipline below 0.50" (3 of 5 has an interval of 0.23 to 0.88) | Judge every discipline |
| D5 | What "beats every baseline (paired test)" means | Higher recall on the held-out low-attention positives than each baseline, and exact one-sided McNemar p < 0.05 for each; Holm-corrected values reported | Require the Holm-corrected values to pass (about 8 wins and no loss per baseline on 30 positives) |
| D6 | GPU budget, hours, and the backlog after downtime | At most 3 hours of model time in any 24 hours, 8 hours while a backlog exists, at any hour. At the budget the work waits; no phase is skipped and no item dropped (Task 13) | A night window (`lab_hours`), or other budgets |
| D7 | Where E5 (claim extraction, 100 items you check) runs | Step 2, after shadow mode, as the build order says | Step 3, as the spec's verification list says |
| D8 | The six interest statements in Task 4 | As written there | Your wording |
| D9 | "Low attention" | Fewer than 10 Hacker News points and fewer than 50 stars 30 days after first appearance | Other thresholds |
| D10 | The lab day | Items first seen between 12:00 UTC and 12:00 UTC the next day; the list is ready about two hours later | Another hour |
| D11 | Parked Step 1 findings | Fix the two that touch Step 2's results (Task 19) | Fix all six of row 36 here |
| D12 | The arXiv intake losses found on 2026-12-01 (`cs.NA` matching nothing; papers announced more than 5 days after submission; one unexplained paper; a bioRxiv count gap) | **Decided by the owner, 2026-12-01:** silent loss of source coverage is an intake correctness issue and belongs to step 1. The fixes are step 1's close-out work (`docs/research/step1-intake-corrections.md`), run after the baseline live run. No task of this plan fixes them, and shadow mode does not start before they are done | — |

Inputs, not decisions: a `github_token` (without it the star-rank baseline is not run), and your 60 labels on the recent papers (the first prevalence figure and the rubric pilot).

## Inputs still pending from Step 1

| Input | Where it comes from | Plan values that depend on it | If it differs from the working figure |
|---|---|---|---|
| Items a day by first sight | `step1-intake-measure.py` after the 24-hour run | Working figure 1,700 technology items a day and about 2 h 20 min of model time, accepted by the owner on 2026-12-01 as a provisional planning assumption. `lab_gpu_seconds_per_day` 10,800; Call 6's threshold of 1,500 rejects; stratum sizes in Task 17 | Above about 2,200 a day a day's work no longer fits 3 hours: the backlog grows, the warning of Task 13 shows, and D6's budget is reopened. Nothing is skipped. Above 1,500 rejects C5 samples 300 |
| How late items arrive | The same script | The lab day (D10): an item belongs to the day it is first seen, whatever its date | A long tail changes nothing in the estimates; the report states the share seen more than 2 days after publication |
| The arXiv never-seen result, and the step 1 intake corrections | `step1-arxiv-check.py`, last comparison after 2026-12-04; `step1-intake-corrections.md` rows 1 to 6 | Every live estimate is conditional on an item being stored, so the report prints the never-seen share beside each recall figure. The corrections add items to each day: `math.NA` about 30 a day, late-announced papers about 49 per cs announcement (both measured on one day, `step1-volume-investigation.md`), so the working figure of 1,600 technology items may rise to about 1,700 | The corrections are a precondition of Task 21, not work of this plan. A never-seen share above 1% on any checked announcement after they are in (assumption) goes back to step 1 before the shadow clock starts |
| Behaviour after a stop of 2 hours or more, and after days or weeks off | The run's stop and restart; step 1's intake corrections | Task 13's catch-up: each missed day becomes a catch-up day with its own list, worked within the catch-up budget | Whether a source can serve a gap of weeks is step 1's work (the arXiv connector reads back 5 days today). A gap a source leaves is listed in the report for those days |
| Database growth a day | The same script | Step 2 adds about 6 screen rows per item a day (4 Gemma, up to 2 Qwen) and up to 2,200 ranking rows; estimated 15 MB a day (assumption) | No plan value changes; reported in Task 22 |
| Parked finding, row 34: replaying an old rejected record can overwrite an item's current text | `step1-decisions.md` | The text a screen reads. Fixed in Task 19; every batch also stores the hash of the text it read | — |
| Parked findings, row 36: "Why not?" can call a run coverage for a repository or site it did not read, and does not map arXiv groups (19) | `step1-decisions.md` | The failing stage of a missed item ("source" or "ingest"). Fixed in Task 19 | — |
| Row 36, the rest (Sources can miss a run's last event; a GitHub redirect leaves a host open after a 429; secrets under 8 characters; stale health after a self-cancel; a record whose id equals a configured value) | `step1-decisions.md` | None | D11 |
| Row 35 | `step1-decisions.md` | None: it records a process departure, not a fault | — |
| The owner's 60 labels | `uv run tnl label` | The prevalence of relevant items (the simulation assumes 3%); the rubric wording on the labelling page | If more than about 40 items a day are relevant, a list of 50 cannot hold 80% of them; the report says what Recall@50 can reach |
| `github_token` | `server/var/config.toml` | The star-rank baseline (Task 8) | Without it the baseline is listed as not run |

## Gate review: criteria fixed before any measurement

The four criteria are the spec's, unchanged. This section fixes how each is computed, so that no reading is chosen after a result is seen. A change to this section after Task 11 starts is recorded in the report with its date and reason.

| # | Criterion (spec) | Computed as |
|---|---|---|
| G1 | Held-out recall at 50 candidates a day ≥ 0.80 overall, ≥ 0.60 on the low-attention subset, no discipline below 0.50 | System `no_ai` with the configuration frozen after E1. A positive counts when its rank in its day's pool is ≤ 50 (≤ 300 under D1's alternative). Held-out set, opened once (Task 24). Point estimates decide; Wilson 95% intervals are printed. Disciplines per D4 |
| G2 | Beats every baseline, including the old system's replay, on low-attention recall (paired test) | Held-out low-attention positives. Baselines: random, recency, star rank, Hacker News score, venue prior, embedding similarity, old-system replay. Per baseline: recall difference, exact one-sided McNemar p, Holm-corrected p, day-level paired bootstrap interval (10,000 resamples, seed 0). Verdict per D5. A baseline that could not be run is named as not judged |
| G3 | Prospective screen sensitivity ≥ 0.90 on the owner's labels | The screen as the primary arm uses it: kept (yes or maybe) in at least one of the three inclusive Gemma passes. Stratified estimate over the 28 counted days, "uncertain" counted as not relevant; the same with "uncertain" as relevant, the single-pass figure, the day-bootstrap interval, the number of confirmed misses and the zero-miss bound are printed. Verdict per D2 |
| G4 | Runs within the measured daily budget on this PC | For each counted day: the model seconds of its whole cycle, from `llm_calls`. Met when the maximum is ≤ `lab_gpu_seconds_per_day` (10,800, D6), so that a day's work fits a day's budget and no backlog builds in normal running; every backlog after an outage returned to zero; and no call went to a backend other than `ollama`. The same sum is computed for the configuration recommended at the gate |

Reported, not gating: precision at 10 and at 50 and estimated Recall@10 and Recall@50 of every arm with intervals; recall of your top picks; lead time to the mainstream marker on the benchmark (the earliest of a Hacker News story that reached 100 points and the first revision of a Wikipedia article, right-censored when neither exists; the outlet panel cannot be rebuilt for past dates); ablation of each channel; flip rate between orderings; C6 re-entries; the agreement of your blind repeats.

Rules fixed now:

- **R1 (E1, spec).** A channel without AI is kept if it adds ≥ 10% unique recall on the development set or reaches ≥ 0.5 recall on its low-attention subset. Unique recall of a channel = positives in its first 50 that no other channel has in its first 50, divided by all positives.
- **R2 (E1).** `no_ai` is one of four fixed configurations: quotas (C1, C2K, C2V) of (20, 15, 15), (30, 10, 10), (10, 20, 20), or rank fusion. The one with the highest development recall at 50 is frozen; a tie, or a lead of fewer than 3 positives for fusion, goes to (20, 15, 15). The primary arm's three quotas follow the winner: (10, 5, 5), (12, 4, 4), (6, 7, 7), or (10, 5, 5) when fusion wins.
- **R3 (E2, spec).** The largest batch size within 3 points of single-item sensitivity.
- **R4 (E3, spec).** The cheapest configuration with sensitivity ≥ 0.90 at a pass rate ≤ 15%; if none, the union, and the volume is accepted.
- **R5 (E4, spec, as it must be read).** At 5 human audits a day one confirmed miss already estimates far more than one miss a week. So: every confirmed miss gets a post-mortem (Task 19); a stratum with 2 or more confirmed misses in the four weeks gets a proposed rule or channel, tested on the development set, applied only after the gate.
- **R6 (E5, spec).** Full text is fetched only if it adds ≥ 15 points of correct claims; automatic comparison only for task classes ≥ 90% correct.
- **R7.** An arm other than the primary one replaces it for step 3 only if its precision at 50 is higher with a day-paired bootstrap 95% interval that excludes 0. It then needs two more labelled weeks before any claim is made for it.
- **R8.** The shadow clock restarts at day 1 when a prompt, a model digest, the rule version, the interest file, a quota or the sample design changes. A fix that changes no stored verdict or list does not restart it; it is listed in the report.
- **R9.** Blind repeats: raw agreement below 0.80 (assumption) is printed at the top of the report as a warning on every label-based figure.
- **If the gate fails** (spec): channels are iterated on the development set only; if no configuration reaches the low-attention target, the report says so with the numbers and proposes a narrower scope.

## Global Constraints

Step 1's constraints stand (`docs/superpowers/plans/2026-11-30-step1-spine-and-intake.md`, Global Constraints). Repeated or added here:

- CPython 3.13.18, `uv` only. One process, one live SQLite file, `127.0.0.1` only. Every connection through `tnl.db.Database`.
- No pay-per-token billing. Product code calls a model only through `Governor.call`, and only the `ollama` backend. No Claude, Codex or Antigravity call is made by the app in Step 2.
- Nothing is discarded or overwritten: no item, text, trace row, screen result, nomination, ranking, sample or label. A label change appends a row. An id the model did not answer is never recorded as "no".
- No single channel, score or threshold removes an item: every screened-out item stays eligible through C1, C2, C5 and C6.
- A budget never removes work. At the GPU budget the cycle waits and resumes; no phase is skipped or shortened and no item dropped because of budget, volume or age. A backlog is shown with its size and the estimated time to clear it.
- Labelling is blind: before a day is locked, no response to the labelling page carries a verdict, a rank, a stratum, a weight, a nomination or an extracted claim.
- The held-out set is scored once (Task 24). No task before it computes a rank for a held-out positive.
- Outbound HTTP: User-Agent `tnl/0.1`, never the owner's name, address or the project's name. Tests never use the network (`httpx.MockTransport`, fake backends). Real requests only in the capture steps a task names and in Tasks 11, 21 to 24. No file over 100 MB is downloaded.
- All timestamps timezone-aware UTC; functions that depend on time take `now: datetime`. Every random choice takes a seed that is stored.
- TDD: failing test first. Before every commit, from `server/`: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, all clean; for `web/`: `npm run check`.
- Git: commit on `v2` only, by path. No push, merge, branch creation or deletion, history rewrite. No AI attribution in any commit message.
- `tnl label`, `tnl bench-screen`, `tnl e0` and `server/bench/screen_v0.json` are not changed. The live server is not stopped by a task before Task 21.
- In `web/src/features/` and `web/src/routes/` no file contains `className`, `style` or a colour.
- Every number in a report carries its count, its interval where one applies, and "estimate" or "measured".

## Review Focus

1. **The model answers a batch with fewer ids, an id twice, or an id that was not asked.** Answered ids are stored; a missing id is asked again in a smaller batch and, if still missing alone, stays unscreened with a trace row; a stranger is ignored and counted. The cycle goes on. (Task 12)
2. **Ollama is not running, a model is missing, or its digest differs from the frozen one.** The cycle stops as `blocked` with the reason, nothing is marked screened, the backlog shows on Sources. (Tasks 12, 13)
3. **The PC was off for days or weeks.** Every missed day becomes its own catch-up day with its own list; the newest day is worked first and the oldest next, so neither waits for ever; at the budget the work waits and is never skipped; a job killed mid-batch resumes that batch. (Tasks 1, 13)
4. **An item's text changes between a screen and a label** (a new version arrives). Each batch stores the hash of the text it read; a sample stores the text it showed. (Tasks 12, 17)
5. **A stratum is empty or smaller than its draw** (a weekend, a day with no second-reader keeps). The sample takes what exists, weights stay exact, spare labels move to the next stratum in a fixed order, and no non-empty stratum is left with no label. (Task 17)

## File map

```
server/src/tnl/
  lab/__init__.py
  lab/config.py        LabConfig, default_config, config_hash, freeze and check
  lab/days.py          lab_day_of, window_of
  lab/features.py      screen_text, discipline_of, compute_features
  lab/nominate.py      C1 and C2 nominations for a day
  lab/rank.py          pure ranking: Signals, screen_score, quota_order, rrf_order
  lab/shortlist.py     signals from the database; one ranking per arm per day
  lab/cycle.py         the daily job: phases, budget, catch-up; `tnl lab`
  lab/sampling.py      the day's stratified label sample
  lab/estimate.py      stratified estimators and intervals
  lab/report.py        tables for the dashboard and the report
  channels/__init__.py
  channels/rules.py    C1
  channels/interest.py C2 and need retrieval
  channels/screen.py   C3 and C5: prompts, one batch through the governor
  channels/rerank.py   token-likelihood and setwise arms
  channels/reentry.py  C6 triggers
  baselines/simple.py  random, recency, Hacker News, stars, venue prior, embedding
  baselines/old_system.py   ported clustering and heat score, replay
  benchmark/cases.py   case files, validation, import
  benchmark/history.py first versions, day pools, attention
  benchmark/metrics.py recall at a budget, McNemar, Holm, bootstrap, lead time
  benchmark/run.py     systems on a set, the held-out seal; `tnl bench`
  benchmark/missed.py  missed items as cases, replay
  migrations/versions/0002_lab.py
  data/interests.toml
  api/routes_label.py, api/routes_lab.py
server/bench/benchmark_v1/   RULES.md, candidates.jsonl, cases.dev.jsonl, cases.holdout.jsonl, coverage.jsonl
server/bench/shadow_v1/      config.json (the frozen configuration)
web/src/features/label/, web/src/features/lab/, web/src/routes/label.tsx, web/src/routes/lab.tsx
docs/research/step2-discovery-lab-report.md, step2-decisions.md
```

Modified: `db/models.py`, `config.py`, `cli.py`, `runtime.py`, `search.py`, `embed.py`, `trace.py`, `ingest.py`, `llm/ollama.py`, `api/app.py`, `api/schemas.py`, `api/routes_sources.py`, `api/routes_trace.py`, and the web Sources and Trace views.

---

## Phase A — Foundations and the channels without AI

### Task 1: Schema, settings and the lab configuration

**Files:**
- Create: `server/src/tnl/migrations/versions/0002_lab.py`, `server/src/tnl/lab/__init__.py`, `server/src/tnl/lab/config.py`, `server/src/tnl/lab/days.py`, `server/tests/lab/__init__.py`, `server/tests/lab/test_config.py`, `server/tests/lab/test_days.py`, `server/tests/db/test_migration_0002.py`
- Modify: `server/src/tnl/db/models.py`, `server/src/tnl/config.py`, `server/tests/test_config.py`

**Interfaces:**
- Produces, tables (all timestamps `UtcDateTime`, JSON columns `Json`):

```
item_features    item_id PK FK, lab_day Date, discipline, text_chars int, screenable bool, rules_version,
                 c1_groups Json, c1_hits Json, c1_score int, computed_at
nominations      id, item_id FK, lab_day, channel, score float, rank int|null, detail Json, version, created_at
                 UNIQUE(item_id, lab_day, channel, version)
lab_cycles       lab_day PK, kind, config_hash, state, phases Json, model_seconds float, started_at, finished_at|null
rankings         id, lab_day, arm, item_id FK, rank int, score float, slot str|null   UNIQUE(lab_day, arm, item_id)
reentries        id, item_id FK, trigger, detail_key, detail Json, triggered_at, lab_day|null, batch_id|null
                 UNIQUE(item_id, trigger, detail_key)
label_samples    id, lab_day, item_id FK, stratum, stratum_size int, stratum_drawn int, weight float,
                 repeat_of int|null, snapshot Json, seed int, drawn_at, locked_at|null   UNIQUE(lab_day, item_id)
labels           id, sample_id FK, decision, top_pick bool, facets Json, reasons Json, note, decided_at
benchmark_cases  id, set_key, case_key UNIQUE, label, category, discipline, ref_scheme, ref_value, item_id|null,
                 first_appeared_at, source_key, low_attention bool|null, attention Json, mainstream_at|null,
                 mainstream_marker|null, evidence Json, snapshot Json|null, origin, missed_item_id|null,
                 failing_stage|null, root_cause|null, fix_ref|null, created_at
benchmark_runs   id, set_key, system, config Json, config_hash, code_version, budget int, started_at,
                 finished_at|null, metrics Json|null
benchmark_results run_id FK, case_id FK, pool_size int, rank int|null, in_budget bool   PK(run_id, case_id)
```
  New nullable columns: `screen_batches.lab_day Date`, `screen_batches.pass_no int` (server default 1), `screen_batch_items.text_hash str`.
  Constants in `models.py`: `CHANNELS = ("C1", "C2K", "C2V", "C2N", "C3", "C5", "C6")`, `CYCLE_STATES = ("running", "waiting", "done", "partial", "blocked")`, `CYCLE_KINDS = ("normal", "catchup")`, `STRATA = ("S1", "S2", "S3", "S4", "S5", "S6")`, `CASE_SETS = ("v1_dev", "v1_holdout", "missed")`.
- Produces, settings (defaults): `lab_enabled: bool = False`, `screen_model: str = "gemma4:12b-it-q4_K_M"`, `reader_model: str = "qwen3.5:9b-q4_K_M"`, `ollama_url: str = "http://127.0.0.1:11434"`, `lab_day_cut_hour: int = 12` (UTC), `lab_gpu_seconds_per_day: int = 10800`, `lab_catchup_gpu_seconds_per_day: int = 28800`, `lab_outage_hours: int = 30`, `lab_hours: tuple[int, int] | None = None`.
- Produces:

```python
# lab/days.py
def lab_day_of(at: datetime, *, cut_hour: int) -> date      # the UTC date on which the item's window starts
def window_of(day: date, *, cut_hour: int) -> tuple[datetime, datetime]   # [start, end), 24 hours, starting on `day` at cut_hour
@dataclass(frozen=True)
class Outage: start: datetime; end: datetime; caught_up_at: datetime | None
def outages(s: Session, *, min_hours: int) -> list[Outage]
def lab_day_for(first_seen_at: datetime, published_at: datetime | None, outages: Sequence[Outage], *, cut_hour: int) -> tuple[date, str]   # day, kind
# lab/config.py
@dataclass(frozen=True)
class LabConfig:
    screen_model: str; reader_model: str; digests: Mapping[str, str]      # model name -> Ollama digest
    prompt_hashes: Mapping[str, str] = {}                                 # prompt version -> SHA-256 of its text
    prompt_inclusive: str = "screen-incl-v1"; prompt_strict: str = "screen-strict-v1"
    rules_version: str = "c1-v1"; interests_version: str = ""             # first 12 hex of the file's SHA-256
    batch_size: int = 10; inclusive_passes: int = 3; body_chars: int = 3000; min_text_chars: int = 200
    c2_top: int = 100; need_top: int = 50; need_window_days: int = 90
    quotas: Mapping[str, int] = {"C3": 20, "C1": 10, "C2K": 5, "C2V": 5, "C6": 5}
    no_ai_quotas: Mapping[str, int] | None = {"C1": 20, "C2K": 15, "C2V": 15}   # None = rank fusion
    list_size: int = 50; min_outside_interest: int = 13; store_top: int = 200
    rerank_top: int = 150; audit_full_max: int = 1500; audit_sample: int = 300
    sample: Mapping[str, int] = {"S1": 2, "S2": 2, "S3": 2, "S4": 2, "S5": 3, "S6": 4}
    repeat_from_day: int = 8; repeat_delay_days: int = 7
    seed: int = 20261201; cut_hour: int = 12
def default_config(settings: Settings, *, digests: Mapping[str, str], interests_version: str,
                   prompt_hashes: Mapping[str, str]) -> LabConfig        # the values above; mapping fields are read-only
def config_hash(config: LabConfig) -> str                    # SHA-256 of the canonical JSON, first 16 hex
def write_frozen(config: LabConfig, path: Path) -> None      # refuses to overwrite an existing file
def read_frozen(path: Path) -> LabConfig | None
FROZEN_PATH: Path                                            # server/bench/shadow_v1/config.json
```

Sources of the defaults: batch 10 and three orderings (`local-model-benchmark.md`); list of 50 (spec, Call 5); 13 outside the interest profile = a quarter of 50, rounded up (spec, Call 3); sample 2/2/2/2/3/4 (`step2-research.md`, design B); every other number is an assumption fixed here and frozen in Task 21.

Lab days after downtime: an outage is a stretch longer than `lab_outage_hours` in which no source run finished; `caught_up_at` is the first moment after it at which every runnable cursor source has completed a run that started after the outage, and `None` until then. An item first seen between the outage's end and `caught_up_at`, whose publication time lies inside the outage, belongs to the lab day of its publication time, with kind `catchup`. Every other item belongs to the lab day of its first sight, kind `normal`. So a PC that was off for 14 days produces 14 catch-up days, each with its own list of 50, and not one day of 24,000 items. The 30 hours and the 8-hour catch-up budget are assumptions (D6).

- [ ] **Step 1: Write the failing tests.**

```python
def test_upgrade_from_0001_keeps_every_row(tmp_path): ...      # a 0001 database with items and a screen batch -> 0002; counts equal
def test_old_screen_batches_read_pass_1_and_no_day(db): ...
def test_nomination_is_unique_per_item_day_channel_version(db): ...
def test_item_first_seen_before_noon_belongs_to_the_day_before():
    assert lab_day_of(datetime(2026, 12, 1, 12, 0, tzinfo=UTC), cut_hour=12) == date(2026, 12, 1)
    assert lab_day_of(datetime(2026, 12, 1, 11, 59, tzinfo=UTC), cut_hour=12) == date(2026, 11, 30)
def test_cut_hour_0_is_the_calendar_day():
    assert lab_day_of(datetime(2023, 5, 5, 23, 59, tzinfo=UTC), cut_hour=0) == date(2023, 5, 5)
def test_window_is_24_hours_and_starts_on_its_day(): ...
def test_item_delivered_after_an_outage_takes_its_publication_day():
    off = Outage(datetime(2026, 12, 1, 8, tzinfo=UTC), datetime(2026, 12, 15, 8, tzinfo=UTC), None)
    seen, published = datetime(2026, 12, 15, 10, tzinfo=UTC), datetime(2026, 12, 7, 9, tzinfo=UTC)
    assert lab_day_for(seen, published, [off], cut_hour=12) == (date(2026, 12, 6), "catchup")
def test_item_published_before_the_outage_stays_on_the_day_it_was_seen(): ...     # kind "normal"
def test_item_without_a_publication_time_stays_on_the_day_it_was_seen(): ...
def test_item_seen_after_the_catch_up_ended_is_normal(): ...
def test_outage_is_a_gap_with_no_finished_run_longer_than_the_setting(db): ...   # 29 h: none; 31 h: one
def test_outage_is_caught_up_only_when_every_cursor_source_has_completed_a_run(db): ...
def test_config_hash_changes_with_any_field(): ...             # one quota changed -> another hash
def test_config_hash_ignores_mapping_order(): ...
def test_frozen_file_is_never_overwritten(tmp_path): ...
def test_sample_sizes_add_up_to_15():
    assert sum(LabConfig(screen_model="a", reader_model="b", digests={}).sample.values()) == 15
def test_lab_is_off_by_default(): assert load_settings(env={}).lab_enabled is False
```

- [ ] **Step 2: Run `uv run pytest tests/lab tests/db/test_migration_0002.py -q`.** Expected: FAIL, `tnl.lab` does not exist.
- [ ] **Step 3: Implement** the migration (`down_revision = "0001"`), the models, the settings and the two modules. `tnl db check` must print nothing on a migrated database.
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the lab schema, settings and the frozen lab configuration`.

### Task 2: C1, the constraint-delta rules

**Files:**
- Create: `server/src/tnl/channels/__init__.py`, `server/src/tnl/channels/rules.py`, `server/tests/channels/__init__.py`, `server/tests/channels/test_rules.py`

**Interfaces:**
- Produces:

```python
RULES_VERSION = "c1-v1"
GROUPS = ("ratio", "percent", "unit", "hardware", "availability", "first")
@dataclass(frozen=True)
class RuleHit: rule: str; group: str; text: str; start: int
def match(title: str, text: str) -> list[RuleHit]          # every hit, in text order, title first
def groups_of(hits: Sequence[RuleHit]) -> list[str]        # distinct groups, in GROUPS order
def score(hits: Sequence[RuleHit]) -> int                  # number of distinct groups, 0..6
def nominates(hits: Sequence[RuleHit]) -> bool
```

The rules of `c1-v1`, case-insensitive:

| Group | Patterns |
|---|---|
| ratio | `\b\d+(?:\.\d+)?\s?(?:x|×)\b` · `\b\d+(?:\.\d+)?[- ]fold\b` · `\b(?:one|two|three|four|five|six|several|\d+)\s+orders? of magnitude\b` |
| percent | `\b\d+(?:\.\d+)?\s?%\s+(?:less|lower|fewer|smaller|faster|higher|better|cheaper|reduction|improvement|savings?)\b` · `\b(?:reduc\w+|cut\w*|lower\w*|improv\w+|sav\w+|shrink\w*)\b[^.]{0,60}?\bby\s+\d+(?:\.\d+)?\s?%` |
| unit | `\b\d+(?:\.\d+)?\s?(?:nW|µW|uW|mW|nJ|µJ|uJ|mJ|kB|MB|µs|us|ms|µA|uA|mA|fps|mm2|mm²)\b` (the unit itself case-sensitive) · `(?:\$|USD\s?)\d` |
| hardware | `\b(?:microcontrollers?|MCUs?|Cortex-M\d*\+?|ESP32|ESP8266|STM32|nRF5\d+|RP2040|Raspberry Pi|Arduino|RISC-V|FPGAs?|CPU-only|single GPU|commodity hardware|smartphones?|battery-powered|batteryless|energy[- ]harvesting|wearables?|edge devices?|embedded)\b` |
| availability | `\b(?:low[- ]cost|off[- ]the[- ]shelf|commercially available|open[- ]sourced?|open hardware|we release|publicly available|mass[- ]produc\w+|inexpensive)\b` |
| first | `\bfor the first time\b` · `\bfirst (?:demonstration|implementation|realization|realisation|report)\b` · `\bto (?:the best of )?our knowledge,? (?:this is )?the first\b` · `\bpreviously (?:impossible|infeasible|impractical)\b` |

`nominates` is true when the hits include `ratio`, `percent` or `first`, or both `unit` and `hardware`. The spec's per-source rules for parts, patents, standards and filings are not written: no such source is active. E1 may change this table on the development set; a change raises `RULES_VERSION`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_ratio_forms():
    for text in ("3.2x lower power", "a 40× speedup", "10-fold reduction", "two orders of magnitude"):
        assert "ratio" in groups_of(match("", text)), text
def test_a_version_number_is_not_a_ratio(): assert match("", "we use PyTorch 2.x and Python 3") == []
def test_percent_needs_a_direction():
    assert groups_of(match("", "reduces memory by 43%")) == ["percent"]
    assert match("", "43% of respondents were students") == []
def test_unit_alone_does_not_nominate(): assert not nominates(match("", "latency of 12 ms"))
def test_unit_with_hardware_nominates(): assert nominates(match("", "runs in 12 ms on a Cortex-M4"))
def test_first_time_nominates(): assert nominates(match("", "demonstrated for the first time"))
def test_score_counts_groups_not_hits(): assert score(match("", "3x and 5x and 7x faster")) == 1
def test_hit_reports_its_text_and_place(): ...
def test_empty_text_gives_no_hit(): assert match("", "") == []
def test_100_kb_of_text_finishes_in_a_second(): ...         # no pattern backtracks without bound
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** with compiled patterns; one `rule` name per pattern (`ratio.times`, `ratio.fold`, …).
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the constraint-delta rule channel (C1)`.

### Task 3: Item features

**Files:**
- Create: `server/src/tnl/lab/features.py`, `server/tests/lab/test_features.py`

**Interfaces:**
- Consumes: `Item`, `ItemSource.raw` (zlib JSON), `Source.role`, `lab_day_of`, `rules.match`, `rules.groups_of`, `rules.score` (Task 2).
- Produces:

```python
DISCIPLINES = ("iot", "embedded", "embedded_ai", "electronics", "robotics", "software", "materials", "other")
ARXIV_DISCIPLINE: Mapping[str, str]       # primary category -> discipline, written out in this module
def screen_text(item: Item, *, body_chars: int) -> tuple[str, str, str]   # title, text, sha256 of "title\n\ntext"
def discipline_of(source_key: str, raw: Mapping[str, Any], title: str, text: str) -> str
def compute_features(s: Session, item_ids: Sequence[int], *, config: LabConfig, now: datetime,
                     outages: Sequence[Outage] = ()) -> int      # rows written; an existing row is kept
```

Rules:
- `screen_text` uses `latest_text` when it is set, else `body`, whitespace collapsed, cut to `body_chars`.
- `screenable` = the item's first source has role `technology` and title plus text has at least `min_text_chars` characters.
- A feature row carries the item's lab day and kind from `lab_day_for`. The benchmark passes no outages and `cut_hour=0`.
- `discipline_of`: arXiv by primary category. Fixed map: `cs.RO` robotics; `eess.SP`, `eess.SY`, `cs.AR`, `physics.app-ph`, `physics.ins-det` electronics; `cond-mat.*` materials; `cs.NI` iot; `cs.OS`, `cs.DC`, `cs.SE`, `cs.PL` software; `cs.LG`, `cs.CV`, `cs.CL`, `cs.AI`, `eess.AS`, `eess.IV` software, unless the title or text matches the hardware rule group of Task 2, then embedded_ai. Any category matching none of these is `other`. A non-arXiv item: embedded when the hardware group matches, else `other`. The map is a starting assumption; the report shows the count per discipline.

- [ ] **Step 1: Write the failing tests.**

```python
def test_latest_text_wins_over_body(db): ...
def test_text_is_cut_and_hashed(db): ...                    # 5,000 characters -> 3,000; the hash covers what was cut
def test_short_item_is_not_screenable(db): ...              # 150 characters -> screenable False, a row is still written
def test_problem_item_is_not_screenable(db): ...
def test_arxiv_primary_category_sets_the_discipline(db): ...   # cs.RO -> robotics; cond-mat.mtrl-sci -> materials
def test_ml_paper_on_a_microcontroller_is_embedded_ai(db): ...
def test_unknown_category_is_other(db): ...
def test_features_are_written_once(db): ...                 # a second call writes 0 rows and changes nothing
def test_item_with_a_broken_raw_record_gets_other_not_an_error(db): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add item features: screening text, discipline and lab day`.

### Task 4: C2, interest and need retrieval

**Files:**
- Create: `server/src/tnl/channels/interest.py`, `server/src/tnl/data/interests.toml`, `server/tests/channels/test_interest.py`
- Modify: `server/src/tnl/search.py` (add `keyword_search_within`), `server/src/tnl/embed.py` (add `vectors_of`), `server/tests/test_search.py`, `server/tests/test_embed.py`

**Interfaces:**
- Produces:

```python
# search.py
def keyword_search_within(s: Session, text: str, item_ids: Sequence[int]) -> list[int]   # bm25 order, only ids that match
# embed.py
def vectors_of(s: Session, item_ids: Sequence[int], *, model: str = EMBED_MODEL) -> dict[int, np.ndarray]   # unit vectors
# channels/interest.py
@dataclass(frozen=True)
class Interest: key: str; text: str
def load_interests(path: Path | None = None) -> tuple[list[Interest], str]    # the list and its version
@dataclass(frozen=True)
class InterestRank: item_id: int; keyword_rank: int | None; vector_rank: int | None; keyword_key: str | None; vector_key: str | None; cosine: float | None
def interest_ranks(s: Session, embedder: Embedder, interests: Sequence[Interest], item_ids: Sequence[int]) -> dict[int, InterestRank]
def need_scores(s: Session, item_ids: Sequence[int], *, now: datetime, window_days: int) -> dict[int, tuple[float, int]]
```

Rules:
- Per statement, the vector rank of an item is its place by cosine among `item_ids` (items with no vector have none); the keyword rank is its place by bm25 among the `item_ids` that match `fts_query(statement)`. An item's rank in each list is its best rank over the statements, with the statement that gave it.
- `need_scores`: for each item, the highest cosine to any problem-role item first seen in the last `window_days`, and that item's id. Live intake only; the benchmark has no problem items.
- `interests.toml`, the seed the owner edits (D8):

```toml
[[interest]]
key = "iot"
text = "Low-power wireless sensors and connected devices: battery life, energy harvesting, LoRa, Bluetooth Low Energy, cellular IoT, provisioning and fleet management"
[[interest]]
key = "embedded"
text = "Firmware and microcontroller systems: real-time operating systems, memory-constrained software, bootloaders, debugging and test tools for embedded devices"
[[interest]]
key = "edge_ai"
text = "Machine learning inference on microcontrollers and small edge hardware: model compression, quantization, on-device learning, keyword spotting, tiny vision models"
[[interest]]
key = "electronics"
text = "Electronic components and circuits: sensors, power management, analog front ends, printed circuit boards, new chips and modules that become available"
[[interest]]
key = "software"
text = "Developer tools and infrastructure software that a small team can build and sell"
[[interest]]
key = "physical_products"
text = "Physical products that combine hardware, firmware and software: manufacturing, cost reduction, certification"
```

- [ ] **Step 1: Write the failing tests.**

```python
def test_keyword_search_within_ignores_items_outside_the_list(db): ...
def test_keyword_search_within_handles_2000_ids(db): ...     # no SQLite variable-limit error
def test_vectors_of_skips_items_without_a_vector(db): ...
def test_item_takes_its_best_rank_over_statements(db): ...
def test_item_with_no_vector_has_a_keyword_rank_only(db): ...
def test_paraphrase_is_found_by_vector_not_keyword(db): ...  # real model: "wake word detection on a tiny low-power chip"
                                                             # ranks "Hello Edge: Keyword Spotting on Microcontrollers" first by vector
def test_interest_file_version_changes_with_its_text(tmp_path): ...
def test_empty_interest_file_is_refused(tmp_path): ...
def test_need_score_ignores_problem_items_older_than_the_window(db): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `keyword_search_within` passes the ids in chunks of 500; cosine is a matrix product on the unit vectors.
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add interest and need retrieval (C2)`.

### Task 5: Nominations and their trace

**Files:**
- Create: `server/src/tnl/lab/nominate.py`, `server/tests/lab/test_nominate.py`

**Interfaces:**
- Consumes: Tasks 1 to 4.
- Produces:

```python
@dataclass(frozen=True)
class NominateStats: items: int; screenable: int; c1: int; c2k: int; c2v: int; c2n: int
def assign_days(db: Database, *, config: LabConfig, now: datetime) -> int    # feature rows for technology items that have none
def day_items(s: Session, day: date) -> list[int]                           # technology items whose feature row carries this lab day
def nominate_day(db: Database, embedder: Embedder, day: date, *, config: LabConfig, now: datetime,
                 with_need: bool = True) -> NominateStats
def add_nomination(s: Session, item_id: int, day: date, channel: str, *, score: float, rank: int | None,
                   detail: dict[str, Any], version: str, now: datetime) -> bool   # False when the row exists
```

Rules: features are computed for every technology item of the day. C1 nominates per `rules.nominates`, score = `rules.score`, detail = the hits. `C2K` and `C2V` nominate the first `c2_top` of each list (rank and statement key in detail); `C2N` the first `need_top` by need score. Every new nomination writes one trace row (`stage="nominate"`, `event="nominated"`, `channel`). Running the day twice writes nothing new.

- [ ] **Step 1: Write the failing tests.**

```python
def test_day_items_takes_the_window_and_technology_only(db): ...
def test_c1_nomination_carries_its_hits(db): ...
def test_c2_nominates_the_first_100_of_each_list(db): ...    # 150 items -> 100 C2K at most, 100 C2V
def test_nomination_writes_one_trace_row(db): ...
def test_second_run_of_a_day_changes_nothing(db): ...        # counts of nominations and traces equal
def test_unscreenable_item_can_still_be_nominated(db): ...   # a 150-character item with "10x" keeps its C1 row
def test_embedder_failure_leaves_c1_and_keyword_nominations(db): ...   # Review Focus of step 1, kept: no vector, no crash
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Store channel nominations with their trace`.

### Task 6: Ranking, pure

**Files:**
- Create: `server/src/tnl/lab/rank.py`, `server/tests/lab/test_rank.py`

**Interfaces:**
- Produces:

```python
VERDICT_VALUE = {"yes": 1.0, "maybe": 0.5, "no": 0.0}
@dataclass(frozen=True)
class Signals:
    item_id: int; first_seen_at: datetime
    c1_score: int; c1_nominated: bool
    c2k_rank: int | None; c2v_rank: int | None; interest: bool      # inside either C2 list's first c2_top
    incl: tuple[str, ...]; strict: str | None; reader: str | None   # verdicts; incl in pass order
    logit: float | None; reentry: bool
    hn_points: float | None = None; cluster_heat: float | None = None
def kept(sig: Signals) -> bool                               # yes or maybe in at least one inclusive pass
def screen_score(sig: Signals) -> float | None               # None when no inclusive pass ran
def channel_lists(signals: Sequence[Signals]) -> dict[str, list[int]]   # "C3", "C1", "C2K", "C2V", "C6", best first
def rrf_order(lists: Mapping[str, Sequence[int]], *, k: int = 60) -> list[int]
def quota_order(lists: Mapping[str, Sequence[int]], quotas: Mapping[str, int], *, size: int,
                outside: Collection[int], min_outside: int) -> list[tuple[int, str]]   # (item, slot), in list order
ARMS = ("primary", "rrf", "no_ai", "screen_only", "logit", "setwise", "random", "recency", "embedding", "hn", "old_system")
def order_arm(arm: str, signals: Sequence[Signals], *, config: LabConfig, seed: int,
              setwise: Sequence[int] | None = None) -> list[tuple[int, float, str | None]] | None   # None = cannot be computed
```

Rules:
- `screen_score` = mean of `VERDICT_VALUE` over the inclusive passes + 0.5 × the strict verdict's value (0 when no strict pass ran). Range 0 to 1.5.
- Lists: `C3` = kept items by `screen_score`, then `c1_score`, then the better C2 rank, then id. `C1` = nominated items by `c1_score`, then `screen_score`, then id. `C2K`, `C2V` by rank. `C6` = re-entered items by `screen_score`.
- `quota_order`: rounds over the channels in the order of `quotas`; in each round a channel with quota left places its best item not yet placed. A channel whose list ends gives its unused places to the fill. The fill takes from `rrf_order` of all lists. If fewer than `min_outside` placed items are in `outside`, fill places and then C2 places are replaced from the bottom by the best unplaced `outside` items of `C3`, then `C1`. The slot is the channel name, `"fill"` or `"outside"`.
- Arms: `primary` = `quota_order` with `config.quotas`. `rrf` = `rrf_order` of the five lists. `no_ai` = `config.no_ai_quotas` over C1, C2K, C2V (rank fusion when `None`), using no screen verdict anywhere. `screen_only` = the `C3` list. `logit` = kept items by `logit`; `None` when no item has one. `setwise` = the given order, then the primary order for the rest; `None` when not given. `random` = a shuffle by seed. `recency` = latest `first_seen_at` first. `embedding` = the `C2V` list. `hn` = by `hn_points`, items with none last in seeded random order. `old_system` = by `cluster_heat`, likewise.

- [ ] **Step 1: Write the failing tests.**

```python
def test_screen_score_of_three_orderings_and_a_strict_pass():
    sig = signals(incl=("yes", "maybe", "no"), strict="yes")
    assert screen_score(sig) == pytest.approx(1.0)           # (1 + 0.5 + 0) / 3 + 0.5 * 1
def test_item_rejected_by_every_pass_is_not_in_c3_but_stays_in_c1(): ...
def test_rrf_puts_a_double_rank_50_above_a_single_rank_1():  # the weakness the quotas answer
    order = rrf_order({"a": list(range(1, 60)), "b": [99] + list(range(60, 110)) + [50]})  # item 50: rank 50 in a, 52 in b
    assert order.index(50) < order.index(99)                 # 1/110 + 1/112 > 1/61
def test_quota_gives_every_channel_its_first_place_in_the_first_five(): ...
def test_unused_quota_goes_to_the_fill(): ...                # C6 empty -> 50 places still filled
def test_no_item_is_placed_twice(): ...
def test_at_least_13_of_50_are_outside_the_interest_profile(): ...
def test_fewer_candidates_than_places_returns_them_all(): ...
def test_no_ai_arm_ignores_screen_verdicts(): ...            # same order with every verdict flipped
def test_logit_arm_is_none_without_scores(): ...
def test_random_arm_is_reproducible_from_its_seed(): ...
def test_ties_break_by_item_id(): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** No database access in this module.
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the ranking arms: quotas, rank fusion and the simple orders`.

---

## Phase B — The benchmark (no AI)

### Task 7: Benchmark rules, case files and import

**Files:**
- Create: `server/bench/benchmark_v1/RULES.md`, `server/src/tnl/benchmark/__init__.py`, `server/src/tnl/benchmark/cases.py`, `server/tests/benchmark/__init__.py`, `server/tests/benchmark/test_cases.py`

**Interfaces:**
- Produces:

```python
POSITIVE_CATEGORIES = ("breakthrough", "overlooked", "niche", "constraint_removing", "commercial")
CONTROL_CATEGORIES = ("incremental", "failed_hype", "popular_irrelevant")
@dataclass(frozen=True)
class Case:
    case_key: str; label: str                   # "positive" | "control"
    category: str; discipline: str; arxiv_id: str; first_appeared: date
    evidence: tuple[str, ...]                   # URLs showing why it counts
    repo: str | None; wikipedia: str | None; note: str
def read_cases(path: Path) -> list[Case]        # JSON lines; raises with the line number on any fault
def split_of(case: Case) -> str                 # "v1_dev" for 2018-2022, "v1_holdout" for 2023-2024, else ValueError
def import_cases(s: Session, cases: Sequence[Case], *, now: datetime) -> int
def targets_met(cases: Sequence[Case], attention: Mapping[str, bool | None]) -> list[str]   # shortfalls as sentences
```

`RULES.md` is written and committed **before any candidate is listed**. Its content, fixed here:
- A positive is an arXiv paper of the configured categories whose first version is dated 2018-01-01 to 2024-12-31 and that later proved to matter. "Proved" needs at least one evidence URL of one of these kinds: a product or part that ships it; adoption in a standard or a widely used library; an award given at least a year later; a later survey or textbook that names it as the origin of a method.
- Categories: breakthrough; overlooked (recognised more than two years after it appeared); niche (important inside one small field); constraint-removing (a large drop in power, memory, cost, size or latency, or something newly possible on cheap hardware); commercial (a company or product was built on it).
- Controls: incremental (a benchmark gain with no later use), failed hype (wide attention, then no use), popular but irrelevant (attention with no technical advance).
- Low attention is computed, never asserted: fewer than 10 Hacker News points and fewer than 50 stars 30 days after the first version (D9).
- Targets: 150 positives, 80 in 2018–2022 and 70 in 2023–2024; at least 35 and 30 of them low-attention; at least 5 per discipline in the held-out years; 60 controls, 20 per kind, 12 development and 8 held-out each. A shortfall is reported with its count; the set is not padded with weaker cases.
- A positive that is not an arXiv paper goes to `coverage.jsonl` with its first-appearance date and source.
- Who decides: the lead drafts with evidence; a model of another provider labels the mixed, shuffled list blind from the first-version text and these rules; the owner settles every disagreement.

- [ ] **Step 1: Write the failing tests.**

```python
def test_case_of_2022_is_development_and_2023_is_held_out(): ...
def test_case_outside_2018_2024_is_refused(): ...
def test_positive_without_evidence_is_refused(tmp_path): ...
def test_duplicate_arxiv_id_is_refused_with_its_line(tmp_path): ...
def test_unknown_category_or_discipline_is_refused(tmp_path): ...
def test_import_is_idempotent(db): ...
def test_shortfalls_are_named():
    assert "held-out low-attention positives: 22 of 30" in " ".join(targets_met(cases, attention))
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Write `RULES.md`, commit it alone** (`Fix the benchmark inclusion rules before collection`), then implement `cases.py`.
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add benchmark case files and their import`.

### Task 8: History: first versions, day pools, attention

**Files:**
- Create: `server/src/tnl/benchmark/history.py`, `server/tests/benchmark/test_history.py`, `server/tests/benchmark/fixtures/` (one captured answer per endpoint)

**Interfaces:**
- Consumes: `Fetcher`, `connectors.arxiv.parse_page` and `groups_of`, `ingest.store_page`, `ids.ids_from_text`.
- Produces:

```python
BENCH_DB: Path                                 # server/var/bench/benchmark_v1.db
ATTENTION_LAG_DAYS = 7; LOW_ATTENTION_DAYS = 30
async def fetch_first_versions(fetcher: Fetcher, arxiv_ids: Sequence[str]) -> dict[str, dict[str, Any]]   # id_list=<id>v1, 50 a request
async def fetch_day_pool(fetcher: Fetcher, day: date, groups: Mapping[str, tuple[str, ...]]) -> list[dict[str, Any]]
def store_pool(db: Database, day: date, rows: Sequence[dict[str, Any]], *, now: datetime) -> int
async def fetch_hn_points(fetcher: Fetcher, start: date, days: int) -> dict[str, float]      # arXiv id -> points of stories posted in the window
async def fetch_stars(fetcher: Fetcher, repo: str, created: date, days: int) -> int | None   # None without a token
async def fetch_wikipedia_created(fetcher: Fetcher, title: str) -> date | None
def set_attention(s: Session, case_key: str, *, hn_30d: float, stars_30d: int | None, repo: str | None, config) -> bool | None
```

Rules:
- A day pool is one `submittedDate:[<day>0000 TO <day>2359]` query per configured category group (`max_results=2000`); when `totalResults` exceeds the entries returned, the next pages are read. Rows whose version is above 1 are fetched again as `v1`. Every stored text is a first version; `first_seen_at` is the submission time; the day is its UTC date.
- Pools are stored in `BENCH_DB` through `store_page` under the `arxiv` source, so identifiers and embeddings work as in live intake. The live database is never written by this module.
- Hacker News: stories whose URL holds `arxiv.org`, posted within the window, read from the Algolia search API by posting time. Points are today's points (assumption: unchanged after 30 days).
- Stars: only for repositories named in an item's text or in a case's `repo`; pages of the stargazers listing with `starred_at`, oldest first, until the window ends.
- Estimated requests for 150 positive days and about 60 control days (assumption: 210 distinct days of about 1,000 papers): about 1,300 to arXiv for pools, about 1,600 for first versions (assumption: 40% of pool papers have a later version; 50 ids a request), 210 to Hacker News. At 3 seconds a request arXiv takes about 2 hours 25 minutes. Embedding about 200,000 pool items at 67 ms takes about 3 hours 45 minutes on the CPU.

- [ ] **Step 1: Capture one real answer per endpoint** with `uv run tnl fetch --out tests/benchmark/fixtures/<name> "<url>"` (4 requests: an arXiv `id_list` with two `v1` ids, an arXiv day query for one group with `max_results=5`, one Algolia query, one MediaWiki revisions query; the stargazers capture needs `github_token` and is skipped without it). Write down each URL in the fixtures' `README.md`.
- [ ] **Step 2: Write the failing tests** against the captures.

```python
def test_first_version_text_is_taken_not_the_latest(): ...   # the fixture's v1 title differs from its latest
def test_day_pool_reads_further_pages_when_the_total_is_larger(): ...
def test_pool_row_above_version_1_is_refetched_as_v1(): ...
def test_arxiv_error_entry_fails_the_fetch(): ...            # HTTP 200 with an error document is not an empty day
def test_pool_is_stored_in_the_benchmark_database_only(tmp_path): ...
def test_hn_points_are_summed_per_arxiv_id(): ...
def test_stars_without_a_token_are_none_not_zero(): ...
def test_wikipedia_missing_page_is_none(): ...
def test_low_attention_is_unknown_when_stars_could_not_be_read_for_a_known_repo(): ...
def test_low_attention_true_below_both_thresholds(): ...     # 9 points, 49 stars -> True; 10 points -> False
```

- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement** `fetch_set(db, fetcher, set_key)` and `embed_bench(db, embedder)` on top of the functions above, resumable: a day already stored is skipped. Task 10 exposes them as `tnl bench fetch --set v1_dev|v1_holdout` and `tnl bench embed`.
- [ ] **Step 5: Run the tests and the full checks; commit** `Add historical fetches: first versions, day pools and attention`.

### Task 9: Baselines, with the old system's replay

**Files:**
- Create: `server/src/tnl/baselines/__init__.py`, `server/src/tnl/baselines/simple.py`, `server/src/tnl/baselines/old_system.py`, `server/tests/baselines/__init__.py`, `server/tests/baselines/test_simple.py`, `server/tests/baselines/test_old_system.py`

**Interfaces:**
- Consumes: `Backend/app/services/clustering.py` (`cosine_similarity`, `cluster_embeddings`, `DEFAULT_THRESHOLD`) and `heat_score` from `Backend/app/agents/trend_tasks.py`, read-only, with their tests in `Backend/tests/`.
- Produces:

```python
# old_system.py — the two functions ported unchanged, with their tests
def cluster_embeddings(vectors: list, threshold: float = DEFAULT_THRESHOLD, min_size: int = 3) -> list[list[int]]
def heat_score(novelty_scores: list[int], article_count: int) -> float
def replay(vectors: Mapping[int, np.ndarray]) -> dict[int, float]    # item -> heat of its cluster; absent = in no cluster
# simple.py
def venue_prior(dev_positive_categories: Sequence[str], all_categories: Sequence[str]) -> dict[str, float]
def order_baseline(name: str, pool: Sequence[PoolItem], *, seed: int, prior: Mapping[str, float] | None = None) -> list[int]
@dataclass(frozen=True)
class PoolItem: item_id: int; submitted_at: datetime; category: str; vector_rank: int | None; hn_points: float | None; stars: int | None; heat: float | None
BASELINES = ("random", "recency", "stars", "hn", "venue_prior", "embedding", "old_system")
```

Rules: `replay` gives every member of a cluster `heat_score([1] * n, n)`, because the old data had no novelty score and the old code read that as 1 (`old-system-forensics.md`). `venue_prior` is fitted on development positives only. In every baseline, items with no value come last in seeded random order. `stars` is absent from a run when no pool item has a star count.

- [ ] **Step 1: Port the legacy tests for the two functions** into `test_old_system.py` (same assertions), and write:

```python
def test_three_near_duplicates_form_a_cluster_and_get_heat_2(): ...   # heat_score([1, 1, 1], 3) == 2.0
def test_item_in_no_cluster_ranks_after_every_clustered_item(): ...
def test_venue_prior_uses_development_cases_only(): ...
def test_recency_puts_the_latest_submission_first(): ...
def test_baseline_order_is_reproducible_from_its_seed(): ...
def test_stars_baseline_is_absent_without_any_star_count(): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the baselines and the old system's replay`.

### Task 10: Metrics, the runner and the held-out seal

**Files:**
- Create: `server/src/tnl/benchmark/metrics.py`, `server/src/tnl/benchmark/run.py`, `server/tests/benchmark/test_metrics.py`, `server/tests/benchmark/test_run.py`
- Modify: `server/src/tnl/cli.py` (add `"tnl.benchmark.run"` to `COMMAND_MODULES`)

**Interfaces:**
- Produces:

```python
# metrics.py
def recall_at(ranks: Sequence[int | None], budget: int) -> tuple[int, int, float, float, float]   # hits, n, value, Wilson low, high
def mcnemar_one_sided(wins: int, losses: int) -> float       # P(X >= wins), X ~ Binomial(wins + losses, 0.5); 1.0 when both are 0
def holm(p_values: Mapping[str, float]) -> dict[str, float]  # adjusted values
def paired_bootstrap(a: Mapping[str, bool], b: Mapping[str, bool], day_of: Mapping[str, date], *, reps: int = 10000, seed: int = 0) -> tuple[float, float]
def unique_recall(in_budget: Mapping[str, Mapping[str, bool]], channel: str) -> float
def lead_time_days(first_appeared: date, mainstream: date | None, cutoff: date) -> tuple[int, bool]   # days, censored
# run.py
SYSTEMS = ("no_ai", "no_ai_20_15_15", "no_ai_30_10_10", "no_ai_10_20_20", "no_ai_rrf", "c1", "c2k", "c2v") + BASELINES   # "no_ai" = the configured quotas
class HoldoutSealedError(RuntimeError): ...
def run_set(db: Database, embedder: Embedder, set_key: str, *, systems: Sequence[str], config: LabConfig,
            budget: int, now: datetime, code_version: str, open_holdout: bool = False) -> list[int]   # benchmark_runs ids
def compare(s: Session, run_id: int, baseline_run_ids: Sequence[int], *, subset: str) -> dict[str, dict[str, float]]
```

Rules:
- The benchmark uses `cut_hour=0`: a pool day is the UTC calendar day of submission. A case's rank is its place in the order of its day's pool (the pool includes the case). Ranks are stored, so recall at any budget is read from one run. A case whose item is missing from the pool has rank `None` and counts as a miss.
- `run_set` on `v1_holdout` raises `HoldoutSealedError` unless `open_holdout` is true, and raises it always when a `benchmark_runs` row for `v1_holdout` exists. One opening runs every system; each run stores `config_hash` and the git commit.
- CLI: `tnl bench import|fetch|embed|run|report`. `tnl bench run --set v1_holdout` needs `--open-holdout`. `tnl bench report --set S --budget N` prints recall, intervals and the paired tests from stored ranks.

- [ ] **Step 1: Write the failing tests.**

```python
def test_recall_with_wilson_interval():
    hits, n, value, low, high = recall_at([3, 51, None, 50] + [1] * 20 + [99] * 16, 50)   # 24 of 40
    assert (hits, n) == (24, 40) and round(low, 3) == 0.446 and round(high, 3) == 0.737
def test_mcnemar_exact_values():
    assert mcnemar_one_sided(8, 0) == pytest.approx(0.0039, abs=1e-4)
    assert mcnemar_one_sided(10, 1) == pytest.approx(0.0059, abs=1e-4)
    assert mcnemar_one_sided(0, 0) == 1.0
def test_holm_orders_and_caps_at_one(): ...
def test_bootstrap_resamples_days_not_cases(): ...           # two cases on one day always move together
def test_unique_recall_counts_only_what_no_other_channel_has(): ...
def test_lead_time_is_censored_without_a_marker(): assert lead_time_days(date(2023, 1, 1), None, date(2026, 12, 1)) == (1430, True)
def test_case_missing_from_its_pool_is_a_miss(db): ...
def test_holdout_run_without_the_flag_is_refused(db): ...
def test_holdout_can_be_opened_once(db): ...                 # a second open raises and stores nothing
def test_development_run_can_repeat(db): ...
def test_run_records_the_configuration_hash_and_commit(db): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add benchmark metrics, the runner and the held-out seal`.

### Task 11: Collect benchmark v1 and run E1

This task produces data and a decision, not code. Held-out cases are collected here; nothing is run on them.

**Files:**
- Create: `server/bench/benchmark_v1/candidates.jsonl`, `cases.dev.jsonl`, `cases.holdout.jsonl`, `coverage.jsonl`, `disagreements.md`, `docs/research/step2-e1.md`

- [ ] **Step 1: Draft candidates** against `RULES.md`: every line with its evidence URLs. Controls and positives in one file.
- [ ] **Step 2: Blind labelling by another provider.** One `codex_task` of kind `research` (difficulty standard): input the shuffled first-version titles and abstracts with dates and `RULES.md`, without the draft labels; output per line `positive`, `control` or `unsure`, the category and one evidence URL it found itself. Check its file before use: one answer per line, no id missing.
- [ ] **Step 3: Write `disagreements.md`** (every line where the two labels differ, both reasons side by side) and give it to the owner. Only lines both labels agree on, or the owner settles, become cases.
- [ ] **Step 4: Fetch** (`uv run tnl bench fetch --set v1_dev`, then `--set v1_holdout`): first versions, pools, attention. Let the embedding job finish on `BENCH_DB` (`uv run tnl bench embed`).
- [ ] **Step 5: Check the targets.** `uv run tnl bench import` prints `targets_met`. A shortfall goes into `step2-e1.md` with its count and to the owner; the set is not padded.
- [ ] **Step 6: Run E1 on the development set only:** `uv run tnl bench run --set v1_dev --systems all --budget 50`, then `uv run tnl bench report --set v1_dev --budget 50` and `--budget 300`. Write `step2-e1.md`: recall at 50 and at 300 with intervals for C1, C2K, C2V, the four `no_ai` configurations and every baseline, overall and on the low-attention subset and per discipline; unique recall per channel; the verdicts of R1 and R2 in one line each.
- [ ] **Step 7: Apply R2**: change the default values of `no_ai_quotas` and `quotas` in `LabConfig` to the winner's. If R1 drops a channel, its quota goes to the fill. Any change to the C1 rule table is made now, on development results only, with a new `RULES_VERSION` and a second run recorded beside the first.
- [ ] **Step 8: Commit** the case files, `step2-e1.md` and the configuration change, each by path.

Acceptance: both case files import without error; the held-out set has no `benchmark_runs` row; `step2-e1.md` states R1 and R2 verdicts with the counts behind them.

---

## Phase C — Screening and the live lists

### Task 12: The screen engine (C3, C5)

**Files:**
- Create: `server/src/tnl/channels/screen.py`, `server/tests/channels/test_screen.py`
- Modify: `server/src/tnl/trace.py` (`record_batch` accepts `lab_day`, `pass_no`, `text_hashes`)

**Interfaces:**
- Consumes: `Governor.call`, `OllamaBackend`, `bench_screen.KEYED_SYSTEM`, `bench_screen.keyed_schema`, `bench_screen.normalise`, `e0.build_screen_prompt`, `trace.record_batch`, `trace.record_screen_results`.
- Produces:

```python
INCLUSIVE_SYSTEM = KEYED_SYSTEM                               # prompt version "screen-incl-v1", unchanged from step 0
STRICT_SYSTEM: str                                            # prompt version "screen-strict-v1"
SCHEMA_VERSION = "keyed-v1"
@dataclass(frozen=True)
class Pass: purpose: str; prompt_version: str; system: str; model: str; pass_no: int
@dataclass(frozen=True)
class PassStats: asked: int; answered: int; unresolved: list[int]; strangers: int; batches: int; seconds: float
def pending_for(s: Session, day: date, p: Pass, item_ids: Sequence[int]) -> list[int]    # items with no result in such a batch
async def run_pass(db: Database, governor: Governor, backend: LLMBackend, day: date, p: Pass, item_ids: Sequence[int], *,
                   config: LabConfig, seed: int, now: Callable[[], datetime], job_id: int | None,
                   should_stop: Callable[[], bool]) -> PassStats
async def model_digest(base_url: str, model: str) -> str      # from Ollama's /api/tags; raises LLMUnavailableError
```

`STRICT_SYSTEM` is `KEYED_SYSTEM` with its verdict line replaced by exactly:

```
- verdict: "yes" only if the text itself reports a measured or demonstrated result, on real hardware or real data, with a stated number or comparison, that removes such a constraint. "maybe" if it claims such an advance but the text gives no measurement. "no" otherwise. When in doubt answer "no".
```

Rules:
- `run_pass` first finishes batches of this pass and day that have members without a result (same members, same order), then shuffles the remaining pending ids with `seed`, cuts them into batches of `config.batch_size`, and for each batch calls `record_batch` (with the day, the pass number and each item's text hash) and one `Governor.call(purpose=p.purpose, prompt_version=p.prompt_version, items=len(batch), scheduled=True)`.
- Answers are stored for the ids that were asked. An id not answered is asked again in a batch half the size, down to one item; an id still unanswered alone gets a trace row (`stage="screen"`, `event="unresolved"`) and no result. An answered id that was not asked is counted in `strangers` and ignored. An id answered twice keeps its first answer.
- `LLMUnavailableError` and `LLMLimitError` end the pass and are raised; `LLMOutputError` and `LLMTimeoutError` count as an unanswered batch. `should_stop()` is checked between batches.
- Ids go to the model as strings of the item id; the prompt carries title and the text of `screen_text`.

- [ ] **Step 1: Write the failing tests** with a fake backend.

```python
def test_every_answer_is_stored_with_its_batch(db): ...
def test_missing_id_is_asked_again_in_a_smaller_batch(db): ...    # 10 asked, 9 answered -> a second call with the tenth
def test_id_never_answered_stays_unscreened_with_a_trace_row(db): ...   # never a "no"
def test_stranger_id_is_counted_and_ignored(db): ...
def test_duplicate_answer_keeps_the_first(db): ...
def test_interrupted_batch_is_finished_with_the_same_neighbours(db): ...   # batch stored, no results -> same order on resume
def test_finished_pass_asks_nothing(db): ...                       # pending_for is empty; no backend call
def test_second_ordering_puts_items_beside_other_neighbours(db): ...   # pass 2 with another seed: at least one batch differs
def test_batch_stores_the_hash_of_the_text_it_read(db): ...
def test_strict_prompt_differs_only_in_the_verdict_line(): ...
def test_unavailable_backend_raises_and_marks_nothing(db): ...
def test_stop_between_batches_leaves_the_rest_pending(db): ...
def test_digest_of_a_missing_model_is_unavailable(): ...           # httpx.MockTransport
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the screen engine: resumable passes through the governor`.

### Task 13: The lab cycle

**Files:**
- Create: `server/src/tnl/lab/cycle.py`, `server/tests/lab/test_cycle.py`
- Modify: `server/src/tnl/runtime.py` (handler `lab.cycle`, schedule every 1,800 s when `lab_enabled`), `server/src/tnl/cli.py` (add `"tnl.lab.cycle"`), `server/tests/test_runtime.py`

**Interfaces:**
- Consumes: Tasks 5, 12, 14, 15, 16, 17 (each phase calls one function; until its task exists the phase is registered as `not_built` and skipped).
- Produces:

```python
JOB_KIND = "lab.cycle"
PHASES = ("features", "incl-1", "reader", "strict", "incl-2", "incl-3", "reader-kept", "reentry",
          "rank-base", "logit", "setwise", "rank-final", "sample")
MODEL_PHASES = ("incl-1", "reader", "strict", "incl-2", "incl-3", "reader-kept", "reentry", "logit", "setwise")
COUNTED = ("features", "incl-1", "reader", "strict", "incl-2", "incl-3", "rank-base", "rank-final", "sample")
ROUND_ONE = ("features", "incl-1", "reader")
def due_days(s: Session, *, now: datetime, cut_hour: int, outages: Sequence[Outage]) -> list[date]   # days with items and no finished cycle, to which nothing more will arrive; oldest first
def next_work(due: Sequence[date], done_round_one: Collection[date], *, newest_share_used: float) -> tuple[date, int] | None   # the day and round to work on now
def model_seconds(s: Session, day: date) -> float                           # a day's whole cycle: latency of its batches and rerank calls
def model_seconds_since(s: Session, since: datetime) -> float               # every lab call sent since then, for the 24-hour budget
@dataclass(frozen=True)
class Backlog: days: int; items: int; seconds_estimate: float; drain_days_estimate: float | None; warning: str | None
def backlog(s: Session, *, now: datetime, settings: Settings) -> Backlog
@dataclass
class CycleParts:
    db: Database; settings: Settings; governor: Governor; embedder: Embedder
    screen_backend: LLMBackend; reader_backend: LLMBackend; yesno: OllamaYesNo | None; config: LabConfig
async def run_cycle(parts: CycleParts, day: date, *, now: Callable[[], datetime], should_stop: Callable[[], bool]) -> str   # the state
def make_handlers(parts: CycleParts) -> dict[str, Handler]
```

Rules:
- A normal lab day is due when its window has closed. A catch-up day is due when its outage is caught up. One `lab.cycle` job does one piece of work and requeues itself (`RetryLater(0, …)`) while any day is due.
- **Order.** The newest due day is worked first, through all its phases, so the current list is not held up by a backlog. Then the other due days, oldest first, in two rounds: round one runs `ROUND_ONE` for every backlog day, so that every waiting item is screened once and read by the second model; round two runs the remaining phases, oldest day first. While more than one day is due, the newest day may use at most half of the 24-hour budget; the rest is kept for the oldest days. Neither the newest nor the oldest can be starved.
- When a frozen file exists the cycle runs with it. Before any model phase it checks that both models' digests, the interest file's version, `RULES_VERSION` and the hashes of the two prompts equal the frozen ones; a difference sets the cycle's state to `blocked` with the reason, and nothing is screened. With no frozen file it runs `default_config` and records the digests it found.
- Phases run in the order of `PHASES`; each is resumable and records `{state, items, seconds, reason}`. `incl-1` screens C1 and C2 nominees in its first batches (spec: when the budget runs short, nominees first). `reader` reads the items `incl-1` rejected with the second model (purpose `audit`); above `audit_full_max` rejects it reads `audit_sample` of them, allocated by `labelling.allocate` over source × discipline × nominated-or-not with a floor of 10. `strict` is purpose `second_read` with the strict prompt. `reader-kept` reads `incl-1`'s keeps with the second model (purpose `second_read`).
- **Budget.** Before each batch of a model phase, `model_seconds_since(now - 24 h)` is compared with `lab_gpu_seconds_per_day`, or with `lab_catchup_gpu_seconds_per_day` while more than one day is due. At the budget the job defers until enough of the 24 hours has passed, and the phase's state is `waiting`. No phase is skipped or shortened for budget, volume or age. Outside `lab_hours`, model phases wait in the same way.
- **Backlog.** `backlog` counts due days and their waiting items; `seconds_estimate` = items × the median model seconds per item of the last 7 finished days (4.9 s when there are none: 2 h 20 min for 1,700 items); `drain_days_estimate` = that ÷ (the catch-up budget − a normal day's seconds), `None` when the budget leaves no spare time. Above 7 days (assumption) `warning` says so and names the setting to raise; health, `/lab` and Sources show it. Nothing is degraded automatically.
- A catch-up day's cycle has kind `catchup`: every phase, lists and traces as on a normal day; no label sample; it never counts toward the 28 days.
- After the screen phases the cycle writes nominations: `C3` for an item kept in at least one inclusive pass (version `screen-incl-v1`, score = the number of passes that kept it), `C5` for an item the first pass rejected and the second reader kept.
- State at the end: `done` when every phase in `COUNTED` is `done`; else `partial` (a phase that is not built, or blocked). Only `done` days count toward the 28 shadow days.
- Each finished phase emits an event (`lab.phase`) for the live stream.
- CLI: `tnl lab cycle [--day D]`, `tnl lab status`, `tnl lab freeze` (used in Task 21; it writes `FROZEN_PATH` from the running configuration and refuses when the file exists).

- [ ] **Step 1: Write the failing tests** with fake phase functions and a fake backend.

```python
def test_open_day_is_not_due(db): ...
def test_fourteen_days_off_give_fourteen_catch_up_days_each_with_its_own_lists(db): ...
def test_catch_up_day_is_not_due_before_its_outage_is_caught_up(db): ...
def test_newest_day_is_worked_first_then_the_oldest(db): ...
def test_newest_day_uses_at_most_half_the_budget_while_a_backlog_exists(db): ...
def test_round_one_covers_every_backlog_day_before_any_second_ordering(db): ...
def test_changed_digest_blocks_the_cycle_before_any_call(db): ...
def test_configuration_other_than_the_frozen_one_blocks(db): ...
def test_nominees_are_in_the_first_batches_of_the_first_pass(db): ...
def test_budget_reached_makes_the_phase_wait_and_it_finishes_later(db): ...   # state "waiting"; no phase is ever "skipped"
def test_catch_up_budget_applies_only_while_a_backlog_exists(db): ...
def test_backlog_estimate_for_14_days_at_8_hours_is_about_6_days(db): ...    # 14 x 1,700 items, 4.9 s each, 8 h budget -> 5.8
def test_backlog_warning_above_7_days_names_the_setting(db): ...
def test_catch_up_day_gets_lists_but_no_sample_and_is_not_counted(db): ...
def test_killed_cycle_resumes_at_the_phase_it_was_in(db): ...       # no result stored twice
def test_done_needs_every_counted_phase(db): ...
def test_reader_samples_300_above_1500_rejects(db): ...
def test_lab_disabled_registers_no_schedule(tmp_path): ...
def test_unavailable_ollama_leaves_the_day_due_and_the_backlog_visible(db): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the daily lab cycle with phases, budget and catch-up`.

### Task 14: The reranking arms

**Files:**
- Create: `server/src/tnl/channels/rerank.py`, `server/tests/channels/test_rerank.py`
- Modify: `server/src/tnl/llm/ollama.py` (add `OllamaYesNo`), `server/tests/llm/test_ollama.py`

**Interfaces:**
- Produces:

```python
RUBRIC: str                                                   # below; prompt versions "logit-v1", "setwise-v1"
class OllamaYesNo:                                            # name = "ollama"; fits Governor.call
    async def complete_json(self, *, system, prompt, schema, model=None, timeout_s=300.0) -> LLMResult   # data = {"p_yes": float}
async def logit_scores(db, governor, backend: OllamaYesNo, day: date, item_ids: Sequence[int], *, config, should_stop) -> dict[int, float]
async def setwise_top(db, governor, backend: LLMBackend, day: date, ordered: Sequence[int], *, config, seed: int, should_stop) -> tuple[list[int], int]   # the first 50, calls made
```

```
RUBRIC = """An item is worth a closer look when all three hold:
1. A concrete advance: something newly possible, or much better than before.
2. Evidence in the text: measured on real hardware or real data.
3. A product could be built on it within a few years.
Judge only from the text given."""
```

Rules:
- `OllamaYesNo` calls Ollama's generate endpoint for one token with the top 20 log probabilities and returns `p_yes = P(yes) / (P(yes) + P(no))`, summing the token forms `yes`, `Yes`, ` yes`, ` Yes` and the same for `no`. When neither form is among the top 20 it raises `LLMOutputError`. The prompt: the rubric, the item's title and text, and "Answer with one word: yes or no."
- `logit_scores` scores items kept in at least one inclusive pass, one call each, and stores each score as a row of `nominations` with channel `C3` and `version="logit-v1"`; only rows of version `screen-incl-v1` mean "C3 nominated it". A failed item has no score.
- `setwise_top`: a max-heap with three children per node over `ordered[:config.rerank_top]`; a comparison shows the model up to four items (shuffled by seed) and asks for the id of the one most worth a closer look (schema: an enum of those ids). Build the heap bottom-up, extract 50. An invalid or failed answer keeps the parent in place. At most 399 calls for 150 items (`step2-research.md`, A).
- Both arms are unproven on this model (`step2-research.md`, Not verified). If the probe of step 1 fails, the `logit` phase is registered as `not_built`, the arm is reported as not run, and nothing else changes.

- [ ] **Step 1: Probe.** One real call: `uv run python -I -c` sending one generate request with `logprobs` to the local Ollama for `gemma4:12b-it-q4_K_M` on the sentence "Answer with one word: yes or no. Is water wet?". Save the answer as `tests/llm/fixtures/ollama_logprobs.json`. If the answer carries no log probabilities, record that in the fixture's README and skip the `OllamaYesNo` tests with that reason.
- [ ] **Step 2: Write the failing tests.**

```python
def test_p_yes_from_the_captured_answer(): ...               # parsed from the fixture, between 0 and 1
def test_token_forms_are_summed(): ...                       # " Yes" 0.5, "yes" 0.2, "no" 0.1 -> 0.875
def test_answer_without_yes_or_no_is_an_output_error(): ...
def test_logit_scores_only_kept_items(db): ...
def test_setwise_returns_50_distinct_items_of_the_150(db): ...
def test_setwise_with_a_perfect_judge_returns_the_true_top_50_in_order(db): ...
def test_setwise_stays_under_399_calls_for_150(db): ...
def test_setwise_invalid_answer_keeps_the_parent(db): ...
def test_setwise_with_fewer_than_50_items_returns_them_all(db): ...
```

- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run the tests and the full checks; commit** `Add the token-likelihood and setwise ranking arms`.

### Task 15: C6, the re-entrant queue

**Files:**
- Create: `server/src/tnl/channels/reentry.py`, `server/tests/channels/test_reentry.py`

**Interfaces:**
- Produces:

```python
TRIGGERS = ("new_version", "new_sighting", "inbound_link")
def find_triggers(s: Session, *, since: datetime, until: datetime) -> list[tuple[int, str, str, dict[str, Any]]]   # item, trigger, detail_key, detail
def record_triggers(s: Session, day: date, *, cut_hour: int, now: datetime) -> list[int]    # item ids to rescreen today
def second_look(s: Session, *, since: date, until: date) -> list[int]      # re-entered items that reached a primary list
```

Rules:
- A trigger fires for a technology item first seen before the day's window when, inside the window: a `version` observation was stored (`detail_key` = the version); an `item_sources` row from another source appeared (`detail_key` = that source's key); or a `links` row pointing at it was created by an item of kind `release`, `story`, `draft` or `article`, or by an item of the `federal_register` source (`detail_key` = the linking item's id).
- Each (item, trigger, detail_key) fires once. A fired item is rescreened by the cycle's `reentry` phase (purpose `rescreen`, the inclusive prompt, the screen model, its latest text), gets a `C6` nomination, and is a candidate of that day's lists with `reentry=True`.
- `second_look` feeds the weekly list of the report: re-entered items that reached the primary list.

- [ ] **Step 1: Write the failing tests.**

```python
def test_new_version_of_an_old_item_fires_once(db): ...
def test_item_first_seen_today_never_re_enters(db): ...
def test_sighting_by_a_second_source_fires(db): ...          # an arXiv paper appears on Hugging Face daily papers
def test_hacker_news_story_linking_an_item_fires(db): ...
def test_link_from_a_problem_question_does_not_fire(db): ...
def test_same_trigger_is_not_recorded_twice(db): ...
def test_rejected_item_that_re_enters_is_a_candidate_again(db): ...   # the spec's step 3 check, in miniature
def test_rescreen_reads_the_latest_text(db): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the re-entrant queue (C6) with the triggers step 1's data can fire`.

### Task 16: The daily lists and the trace

**Files:**
- Create: `server/src/tnl/lab/shortlist.py`, `server/tests/lab/test_shortlist.py`
- Modify: `server/src/tnl/trace.py` (status from nominations and rankings), `server/tests/test_trace.py`, `server/src/tnl/api/schemas.py`, `server/src/tnl/api/routes_trace.py`, `web/src/features/trace/traceModel.ts`, `web/src/features/trace/TraceView.tsx`, `web/src/features/trace/trace.test.tsx`

**Interfaces:**
- Consumes: `rank.order_arm`, nominations, screen results, `baselines.old_system.replay`, `rerank.setwise_top`'s stored order.
- Produces:

```python
def signals_for(s: Session, day: date, *, config: LabConfig) -> list[Signals]     # candidates: the day's technology items and its re-entries
def build_rankings(db: Database, day: date, *, config: LabConfig, arms: Sequence[str], now: datetime) -> dict[str, int | None]   # arm -> rows, None = not computed
def list_of(s: Session, day: date, arm: str, *, size: int = 50) -> list[int]
# trace.py
@dataclass(frozen=True)
class RankView: lab_day: date; arm: str; rank: int; slot: str | None
# TraceView gains: nominations: list[Nomination]; ranks: list[RankView]
```

Rules:
- `rankings` holds the first `config.store_top` (200) places of every computed arm for the day; an arm that cannot be computed (no logit scores, no setwise order) writes nothing and is listed as not computed in `lab_cycles.phases`. Live `hn_points` = points of Hacker News stories linking the item, as observed by the cut. Live `cluster_heat` = `replay` over the vectors of technology and attention items first seen in the 7 days up to the cut.
- Rankings of a day are written once; a second call writes nothing.
- `Status` of an item, replacing step 1's fixed sentence:
  - no feature row yet: `fell_out_at="screen"`, "Not screened yet: the cycle for <day> has not run."
  - unscreenable: `fell_out_at="screen"`, "Not screened: <reason>." (role or text length), with any nominations named;
  - rejected in every pass and never nominated: `fell_out_at="screen"`, "Screened out: no in <n> of <n> screens, and no channel nominated it.";
  - nominated or kept, not in the primary 50: `fell_out_at="rank"`, "Nominated by <channels>. Place <r> in the primary list of <day>; the list holds 50." (or "below place 200");
  - in the primary 50: `shown=True`, `fell_out_at=None`, "Place <r> on <day> (<slot>)."
  The disagreement sentence of step 1 ("The <n> screens disagree: …") is kept.

- [ ] **Step 1: Write the failing tests.**

```python
def test_signals_collect_every_pass_and_channel(db): ...
def test_re_entered_item_is_a_candidate_of_today(db): ...
def test_each_arm_writes_at_most_200_places(db): ...
def test_arm_without_its_input_writes_nothing_and_is_named(db): ...
def test_rankings_of_a_day_are_written_once(db): ...
def test_live_old_system_uses_a_7_day_window(db): ...
def test_status_of_an_item_rejected_everywhere(db): ...       # fell_out_at "screen", "no in 4 of 4 screens"
def test_status_names_the_place_and_the_day(db): ...          # "Place 212 in the primary list of 2026-12-20"
def test_status_of_a_shown_item(db): ...                      # shown True, "Place 14 on 2026-12-20 (C1)."
def test_status_before_the_cycle_ran(db): ...
def test_trace_lists_nominations_with_their_channel(db): ...
```
  Web: `trace.test.tsx` gains a case that the trace view shows nominations and places.

- [ ] **Step 2: Run them.** Expected: FAIL (and step 1's `test_unscreened_item_says_so` now asserts the new sentence).
- [ ] **Step 3: Implement**, regenerate the web client (`npm run api`), update the view.
- [ ] **Step 4: Run the server and web checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Build the daily lists per arm and explain each item's place in its trace`.

---

## Phase D — Labels and observability

### Task 17: The label sample and the estimators

**Files:**
- Create: `server/src/tnl/lab/sampling.py`, `server/src/tnl/lab/estimate.py`, `server/tests/lab/test_sampling.py`, `server/tests/lab/test_estimate.py`

**Interfaces:**
- Produces:

```python
# sampling.py
SPILL = ("S5", "S6", "S4", "S3", "S2", "S1")                  # where a stratum's unused labels go, in this order
def strata_of(signals: Sequence[Signals], lists: Mapping[str, Sequence[int]]) -> dict[str, list[int]]
def draw_sample(db: Database, day: date, *, config: LabConfig, shadow_day_no: int | None, now: datetime) -> int   # rows written
# estimate.py
@dataclass(frozen=True)
class Estimate: value: float | None; low: float | None; high: float | None; labels: int; positives: int; method: str
@dataclass(frozen=True)
class Labelled: lab_day: date; item_id: int; stratum: str; weight: float; decision: str; top_pick: bool
def sensitivity(rows: Sequence[Labelled], kept: Collection[int], *, uncertain_relevant: bool = False) -> Estimate
def precision_at(rows: Sequence[Labelled], in_list: Collection[tuple[date, int]]) -> Estimate
def recall_at(rows: Sequence[Labelled], in_list: Collection[tuple[date, int]], *, top_picks: bool = False) -> Estimate
def confirmed_misses(rows: Sequence[Labelled], kept: Collection[int]) -> list[Labelled]
def zero_miss_bound(stratum_size: int, labels: int) -> float  # upper count of relevant items when none was found: N * (1 - 0.05 ** (1 / n))
def repeat_agreement(pairs: Sequence[tuple[str, str]]) -> tuple[float, float]   # raw agreement, Cohen's kappa
```

Rules:
- Strata, exclusive, in this order of precedence: **S1** the primary list's places 1–10; **S2** its places 11–50; **S3** in the first 50 of another arm among `rrf`, `no_ai`, `screen_only`, `logit`, `setwise` only; **S4** nominated by any channel or kept in any inclusive pass, in no list; **S5** rejected by every inclusive pass, kept by the second reader, not nominated; **S6** every other screenable item of the day. Unscreenable items are outside the frame and are counted in the report.
- A sample is drawn for normal days only. A catch-up day has none: its items are dated by publication, an approximation, so it is kept out of every estimate.
- The draw: `config.sample[stratum]` items per stratum without replacement, by `random.Random(config.seed + day.toordinal())`. A stratum smaller than its draw is taken whole and its unused labels go to the next stratum of `SPILL` that has items left. No stratum with items is left with no label; if the total cannot satisfy that, the smallest draws are reduced last.
- From shadow day `repeat_from_day` on, one S3 label becomes a blind repeat: an item sampled at least `repeat_delay_days` lab days earlier, chosen by the same generator, stored with `repeat_of` and weight 0.
- A sample row stores `stratum_size`, `stratum_drawn`, `weight = stratum_size / stratum_drawn` and a snapshot of the title, text, source name, date and URL shown.
- Estimators: a group's relevant total is the sum of weights of relevant labels in it. Sensitivity = total among `kept` ÷ total. Precision at a list = weighted relevant in the list ÷ weighted labels in the list. Recall at a list = total inside ÷ total. Intervals: percentile bootstrap over lab days (10,000 resamples, seed 0); `None` when fewer than 2 days carry labels. Repeats (weight 0) enter only `repeat_agreement`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_every_screenable_item_is_in_exactly_one_stratum(): ...
def test_default_day_draws_15_with_the_planned_split(db): ...     # 2/2/2/2/3/4
def test_small_stratum_is_taken_whole_and_spills(db): ...         # S5 holds 1 item -> 1 from S5, 6 from S6
def test_empty_stratum_draws_nothing_and_weights_stay_exact(db): ...
def test_no_non_empty_stratum_is_left_unlabelled(db): ...         # a day of 9 items in 6 strata
def test_weight_is_size_over_drawn(db): ...
def test_sample_is_reproducible_from_the_seed_and_day(db): ...
def test_sample_of_a_day_is_drawn_once(db): ...
def test_repeat_appears_from_day_8_with_weight_0(db): ...
def test_sample_snapshot_keeps_the_text_shown(db): ...            # a later version does not change it
def test_sensitivity_weights_each_label():
    rows = [labelled("S2", 20.0, "relevant", item=1), labelled("S6", 180.0, "relevant", item=2), labelled("S6", 180.0, "not_relevant", item=3)]
    assert sensitivity(rows, kept={1}).value == pytest.approx(0.1)       # 20 / (20 + 180)
def test_uncertain_counts_only_when_asked(): ...
def test_no_relevant_label_gives_no_value_not_one(): ...
def test_zero_miss_bound(): assert zero_miss_bound(735 * 28, 112) == pytest.approx(543, abs=1)
def test_bootstrap_resamples_days(): ...
def test_kappa_of_perfect_agreement_is_one(): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the stratified label sample and its estimators`.

### Task 18: The blind labelling page

**Files:**
- Create: `server/src/tnl/api/routes_label.py`, `server/tests/api/test_label.py`, `web/src/features/label/LabelView.tsx`, `web/src/features/label/useLabels.ts`, `web/src/features/label/label.test.tsx`, `web/src/routes/label.tsx`
- Modify: `server/src/tnl/api/app.py`, `server/src/tnl/api/schemas.py`, `web/src/design/ui/AppShell.tsx` (one navigation entry)

**Interfaces:**
- Consumes: `label_samples`, `labels`, `labelling.DECISIONS`, `FACETS`, `FACET_VALUES`, `REASONS`, `NOTE_LIMIT`.
- Produces, API:

```
GET  /api/label/days                     -> [{lab_day, items, decided, locked}]
GET  /api/label/days/{day}               -> {lab_day, locked, items: [{sample_id, title, text, source, published, url, label|null}]}
PUT  /api/label/samples/{sample_id}      body {decision, top_pick, facets, reasons, note} -> the stored label
POST /api/label/days/{day}/lock          -> 409 while an item is undecided
GET  /api/label/days/{day}/reveal        -> 409 before the lock; then per item: stratum, weight, verdicts, nominations, places
```

Rules:
- Before the lock, no response of these routes holds any of: `stratum`, `weight`, `verdict`, `claim`, `rank`, `slot`, `channel`, `arm`, `repeat_of`. Items come in a fixed random order (the sample's own seed), repeats mixed in.
- `PUT` appends a `labels` row; the latest row is the label. After the lock it answers 409.
- The page shows the day's items one at a time with the three questions, the decision, top pick, reasons and a note, and the keys of the step 0 page (`1` `2` `3`, `S`, `T` `P` `I`, `J`/`K`, `U`, `N`, `O`). The criteria text is the one in `server/bench/labels/README.md` ("What you decide"). It uses `web/src/design/ui` primitives only.

- [ ] **Step 1: Write the failing tests.**

```python
BLIND = {"stratum", "weight", "verdict", "claim", "rank", "slot", "channel", "arm", "repeat_of"}
def test_day_response_carries_no_blind_field(client):
    body = client.get("/api/label/days/2026-12-20").json()
    assert not BLIND & keys_anywhere(body)
def test_label_change_appends_a_row(client, db): ...
def test_lock_is_refused_while_an_item_is_undecided(client): ...
def test_label_after_the_lock_is_refused(client): ...
def test_reveal_before_the_lock_is_refused(client): ...
def test_reveal_after_the_lock_names_stratum_and_verdicts(client): ...
def test_repeat_is_not_distinguishable_before_the_lock(client): ...
def test_unknown_decision_is_a_422(client): ...
def test_label_request_from_another_origin_is_refused(client): ...   # step 1's origin rule holds for the new routes
```
  Web: the view renders an item, a key press stores a decision, the lock button is disabled while one is undecided.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement**, regenerate the client.
- [ ] **Step 4: Run the server and web checks; open `/label` in the browser pane against a seeded database** and label one day by keyboard.
- [ ] **Step 5: Commit** `Add the blind daily labelling page`.

### Task 19: Missed items as benchmark cases, and two carry-over fixes

**Files:**
- Create: `server/src/tnl/benchmark/missed.py`, `server/tests/benchmark/test_missed.py`
- Modify: `server/src/tnl/trace.py` (`record_missed` promotes; `why_not` coverage by partition and arXiv group), `server/src/tnl/ingest.py` (`replay_rejected`), `server/tests/test_trace.py`, `server/tests/test_ingest.py`, `server/src/tnl/api/routes_trace.py`, `web/src/features/trace/MissedForm.tsx`

**Interfaces:**
- Produces:

```python
STAGES = ("source", "ingest", "pending", "screen", "rank", "shown")
def classify_stage(db: Database, s: Session, reference: str, *, now: datetime) -> tuple[str, int | None]   # stage, item id if stored
def promote_missed(db: Database, s: Session, missed_id: int, *, now: datetime) -> int     # benchmark_cases id; one case per missed row
def refresh_pending(db: Database, s: Session, *, now: datetime) -> int                    # cases at "pending" whose day has now cycled
def replay_missed(db: Database, *, config: LabConfig) -> list[tuple[str, str, int | None]]   # case_key, stage today, place today
```

Rules:
- Stages: `source` no active source reads this kind of reference; `ingest` a source reads it and the item is not stored; `pending` stored, its lab day has not finished; `screen` rejected by every pass and nominated by no channel; `rank` nominated or kept, never in a primary list; `shown` it was in a primary list (kept as a case: the list did not get it noticed).
- A case stores `origin="missed"`, `set_key="missed"`, the reference, the note (where and when it was found), and a snapshot: title and text as stored, first seen, sightings, nominations, every screen verdict with its batch, model and prompt, places per arm, and the configuration hash. `root_cause` and `fix_ref` are filled by hand in the post-mortem.
- Missed cases are a regression list. They never enter the label sample, the held-out set or any estimate; the report shows them as "known misses" with `replay_missed`'s answer for the current configuration.
- Fix of parked finding 19: `why_not` counts a run as coverage for a GitHub repository or Stack Exchange site only when that partition was read without error in that run, and maps an arXiv id's categories to its group before judging coverage.
- Fix of parked finding in row 34: `replay_rejected` never replaces an item's `latest_text` with a record older than the one that set it.

- [ ] **Step 1: Write the failing tests.**

```python
def test_reference_no_source_reads_is_stage_source(db): ...
def test_absent_item_of_a_running_source_is_stage_ingest(db): ...
def test_item_of_an_unfinished_day_is_pending_then_refreshed(db): ...
def test_item_rejected_everywhere_is_stage_screen(db): ...
def test_nominated_item_outside_every_list_is_stage_rank(db): ...
def test_item_that_was_in_the_list_is_stage_shown(db): ...
def test_recording_a_missed_item_creates_one_case_with_a_snapshot(db): ...
def test_recording_it_twice_keeps_one_case(db): ...
def test_missed_item_is_never_drawn_into_a_label_sample(db): ...
def test_replay_reports_the_place_under_the_current_configuration(db): ...
def test_run_that_failed_a_repository_is_not_coverage_for_it(db): ...       # finding 19
def test_arxiv_id_is_judged_against_its_own_group(db): ...                  # finding 19
def test_replay_of_an_old_rejected_record_keeps_the_newer_text(db): ...     # row 34
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the server and web checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Turn missed items into replayable cases; fix two parked step 1 findings`.

### Task 20: The lab dashboard and the backlog

**Files:**
- Create: `server/src/tnl/lab/report.py`, `server/src/tnl/api/routes_lab.py`, `server/tests/lab/test_report.py`, `server/tests/api/test_lab.py`, `web/src/features/lab/LabView.tsx`, `web/src/features/lab/useLab.ts`, `web/src/features/lab/lab.test.tsx`, `web/src/routes/lab.tsx`
- Modify: `server/src/tnl/api/routes_sources.py` and `schemas.py` (`BacklogOut.unscreened`, `oldest_unscreened_day`), `web/src/features/sources/SourcesView.tsx`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class DayRow:
    lab_day: date; kind: str; state: str; items: int; screenable: int; unscreened: int
    nominated: dict[str, int]; unique: dict[str, int]         # per channel; unique = nominated by that channel only
    kept_first_pass: int; kept_any_pass: int; flipped: int    # flipped = kept in some inclusive passes and not in others
    reader_kept: int; reentries: int; model_seconds: float; waiting: list[str]
    labels_due: int; labels_done: int; locked: bool
def day_rows(s: Session, *, last: int = 35) -> list[DayRow]
def shadow_days(s: Session, frozen_hash: str) -> list[date]   # days in state "done" under the frozen configuration, in order
def estimates(s: Session, days: Sequence[date], *, config: LabConfig) -> dict[str, Any]     # locked days only
```
  API: `GET /api/lab/days` → the rows; `GET /api/lab/estimates` → sensitivity (both readings), precision and recall at 10 and 50 per arm, confirmed misses, repeat agreement, over locked shadow days only.

- [ ] **Step 1: Write the failing tests.**

```python
def test_unique_counts_items_only_one_channel_nominated(db): ...
def test_flipped_counts_items_kept_in_some_passes_only(db): ...
def test_unscreened_backlog_names_its_oldest_day(db): ...
def test_shadow_days_skip_partial_days_and_other_configurations(db): ...
def test_estimates_use_locked_days_only(db): ...              # an unlocked day's labels change nothing
def test_sources_response_carries_the_unscreened_backlog(client): ...
```
  Web: the lab view renders one row per day; Sources shows the backlog line.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement**, regenerate the client. One table on `/lab`, no chart.
- [ ] **Step 4: Run the server and web checks; look at `/lab` and `/sources` in the browser pane.**
- [ ] **Step 5: Commit** `Add the lab dashboard table and the unscreened backlog`.

---

## Phase E — Run, measure, gate

### Task 21: Pilot and freeze

- [ ] **Step 1: Turn the lab on.** With the owner: set `lab_enabled = true` in `server/var/config.toml`, restart `uv run tnl` once. Check `uv run tnl lab status`: both models present, their digests printed.
- [ ] **Step 2: Three pilot days.** After each cycle check: every counted phase `done`; model seconds under 10,800; no unresolved id left without a trace row; `/lab` shows the day; "Why not?" for one listed and one rejected item reads correctly. Fix faults by the normal task cycle (failing test first).
- [ ] **Step 3: Rubric pilot.** The owner labels the three pilot days. These labels are not counted. Wording changes to the criteria text are made now.
- [ ] **Step 4: Measure, write `docs/research/step2-pilot.md`:** items and screenable items a day, model seconds per phase, keep rate per pass, flip rate, reader keeps, stratum sizes, minutes the owner needed. State whether Call 6's threshold and D6's budget hold at the measured volume.
- [ ] **Step 5: Freeze.** `uv run tnl lab freeze` writes `server/bench/shadow_v1/config.json` (configuration, its hash, model digests, the SHA-256 of both prompts, the rule and interest versions). Commit it and `step2-pilot.md` by path. From here R8 applies.

Acceptance: three consecutive `done` days under one configuration; the frozen file committed; the owner has labelled a pilot day in under 20 minutes (assumption) or the sample size was changed before the freeze.

### Task 22: Four weeks of shadow mode

- [ ] **Step 1: Run.** 28 lab days in state `done` under the frozen hash, each labelled and locked by the owner. A `partial` or `blocked` day does not count, nor does a catch-up day after an outage; the run is extended by them and the clock does not restart. Labels may lag; a day is judged from the stored snapshot whenever it is labelled.
- [ ] **Step 2: Weekly check (four times), appended to `docs/research/step2-shadow-log.md`:** counted days so far; backlog zero; maximum model seconds; both digests unchanged; sources healthy (`/sources`); labels done; missed items recorded and their stages; database size. Estimates are not looked at before the last lock, except the count of confirmed misses, which opens post-mortems (R5).
- [ ] **Step 3: Post-mortem for every confirmed miss and every missed item** in `step2-shadow-log.md`: the item, the stage, the verdicts and neighbours, the cause as far as it can be told, a proposed rule or channel. Nothing in the frozen configuration changes.
- [ ] **Step 4: In parallel, allowed by the spec:** the design pass, source-registry metrics, problem-intake checks. Not allowed: matching, fusion, opportunity cards.

Acceptance: 28 counted, locked days; four weekly entries; a post-mortem per confirmed miss.

### Task 23: The experiments on the shadow data

**Files:**
- Create: `server/src/tnl/lab/experiments.py`, `server/tests/lab/test_experiments.py`, `docs/research/step2-experiments.md`

**Interfaces:**
- Produces:

```python
def e3_table(rows: Sequence[Labelled], verdicts: Mapping[str, Mapping[int, str]], totals: Mapping[str, tuple[int, int]],
             seconds_per_item: Mapping[str, float]) -> list[dict[str, Any]]    # per configuration: sensitivity, interval, pass rate, cost
def e3_choice(table: Sequence[dict[str, Any]]) -> str         # R4
def e2_choice(sensitivity_by_batch: Mapping[int, float]) -> int   # R3
def ablate(signals_by_day, rows: Sequence[Labelled], *, config: LabConfig, drop: str) -> dict[str, Estimate]   # primary arm without one channel
def learned_ranker_cv(features: np.ndarray, labels: np.ndarray, weights: np.ndarray, *, folds_by_day: Sequence[int]) -> float   # exploratory
```

- [ ] **Step 1: Write the failing tests** (`e3_choice` picks the cheapest row with sensitivity ≥ 0.90 and pass rate ≤ 0.15, else `"union"`; `e2_choice` returns 30 for {1: 0.93, 10: 0.92, 30: 0.91} and 10 for {1: 0.93, 10: 0.92, 30: 0.89}; `ablate` without C1 never lists an item only C1 placed; the ranker's folds never split a day). Run: FAIL. Implement. Run: PASS. Commit `Add the shadow-data experiments`.
- [ ] **Step 2: E3.** From stored verdicts, no new model run: strict alone; inclusive, first pass; inclusive, any of three orderings; first pass or second reader; second reader alone (its `audit` and `second_read` verdicts together; on a day where the audit read a sample of 300, those rows carry their sampling weight). Sensitivity with interval, pass rate over all screened items, seconds an item. Apply R4.
- [ ] **Step 3: E2.** Screen the labelled items again with the screen model at batch 1, 10 and 30, two orderings each (seeds 101 and 102), purpose `rescreen`, in a scratch database (`server/var/lab/e2.db`, same schema) holding copies of the labelled items, so that no live trace changes. Weighted sensitivity per batch size. Apply R3.
- [ ] **Step 4: E4.** Confirmed misses per stratum and source; the zero-miss bound for strata with none; R5's verdict per stratum.
- [ ] **Step 5: Ablations.** The primary arm without C1, C2K, C2V, C3, C6 in turn: precision and estimated recall at 50, from stored signals. Flip analysis: precision of items kept in 1, 2 and 3 of the orderings.
- [ ] **Step 6: E5 (D7).** 100 items drawn at random from the 28 primary lists. Abstract arm: the claim the first pass stored. Full-text arm, arXiv items only: one capture first (`arxiv.org/html/<id>v1`; if the page does not exist for a paper it is marked "no full text"), then the same extraction prompt over the first 12,000 characters of the full text (assumption). The owner marks each claim correct, wrong or absent in `server/var/lab/e5/claims.md`, blind to the arm. Apply R6.
- [ ] **Step 7: Exploratory, labelled as such.** `learned_ranker_cv`: regularised logistic regression on the item vector, `c1_score`, the C2 ranks and `screen_score`, cross-validated by day. One paragraph in the report; no decision rests on it.
- [ ] **Step 8: Write `step2-experiments.md`** and commit it by path.

### Task 24: Open the held-out set, write the report, gate review

**Files:**
- Create: `docs/research/step2-discovery-lab-report.md`, `docs/research/step2-decisions.md`

- [ ] **Step 1: Confirm before opening:** the `no_ai` configuration hash equals the one frozen after E1; the held-out set has no run; D1, D4 and D5 are answered in writing.
- [ ] **Step 2: Open once:** `uv run tnl bench run --set v1_holdout --systems all --budget 50 --open-holdout`. The same opening computes the 300 budget from the stored ranks; nothing is run again.
- [ ] **Step 3: Write the report.** One table per criterion G1 to G4 with its verdict; then, each with counts and intervals: benchmark recall overall, low-attention, per discipline, per source type (arXiv only, with the coverage list beside it); every baseline with its paired test; false-positive rate on the controls; lead time with the censored share; per-channel ablation on the benchmark and on shadow data; prospective sensitivity in every reading; precision and recall at 10 and 50 per arm; top-pick recall; audit miss estimates; model seconds a day and the budget of the recommended production configuration; calls to subscription CLIs (zero); the never-seen share from Step 1; known misses and their replay; blind-repeat agreement; every "not run" and why. Known limits as the spec lists them.
- [ ] **Step 4: Write `step2-decisions.md`:** every departure from this plan, why, and its cost if wrong.
- [ ] **Step 5: Commit both by path. Gate review with the owner** against G1 to G4. A pass opens step 3. A fail follows "If the gate fails" above; the held-out set stays opened and is not used again for tuning.

Acceptance: every metric the spec names under "Metrics" appears in the report or is listed as not measurable with the reason; each of G1 to G4 has a verdict line computed as this plan fixed it.

---

## Order and dependencies

- Tasks 1 to 6, then 7 to 10, are code with fake inputs and can be built while Step 1's remaining measurements arrive, once the owner lets Step 2 start.
- Task 11 (benchmark collection and E1) must finish before Task 21's freeze: R2 sets quotas of the frozen configuration. Its held-out fetch may still be running while Phase C is built.
- Tasks 12 to 16 depend on 1 to 6; Task 13 registers later phases as they arrive (14, 15, 16, 17).
- Tasks 17 to 20 depend on 16.
- Task 21 needs the live server restarted once, with the owner. Tasks 22 to 24 are calendar time: 3 pilot days, 28 counted days, then about 3 days.
- Loss-critical tasks, to be reviewed by a second model on code and tests, not on prose: 12, 13, 16, 17, 18 (blindness), 10 (the seal).

## After this plan

Step 3 (capabilities: the deep pass, facet extraction, the capability ledger, re-entrant triggers in production, Radar) is planned from the gate report. If the gate fails, the next plan is the iteration the report proposes, not step 3.
