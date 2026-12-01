# Step 2 — Discovery Lab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Approved, not started.** The owner approved this plan on 2026-12-01 and closed Step 2 planning. Implementation starts only when Step 1 has passed its final gate: the 24-hour live run (`docs/research/step1-intake.md`) and the intake corrections (`docs/research/step1-intake-corrections.md`, with TD-1 and TD-3 of `docs/research/tech-debt-register.md`). How it is executed is in the section "Execution" at the end.

**Goal:** Measure whether discovery works before anything is built on it: a point-in-time benchmark with baselines, the channels C1, C2, C3, C5 and C6 running on live intake in shadow mode for four weeks with the owner's blind labels, and a written report judged against criteria fixed in this plan.

**Architecture:** One daily job, the lab cycle, works through each day's new technology items in phases: features and the rule and retrieval channels (no AI), then the local-model screens in several orderings, then several ranking arms that each write their own list of 50. A stratified sample of each day goes to a blind labelling page; estimators turn the labels into sensitivity, precision and recall with intervals. The benchmark lives in a second SQLite file with the same schema, so the channels without AI and the baselines run on historical days unchanged; the language models are never scored on history.

**Tech Stack:** As step 1 (Python 3.13.18, uv, SQLAlchemy 2.1, Alembic, SQLite 3.53.1, FastEmbed `BAAI/bge-small-en-v1.5`, FastAPI, the web app in `web/`). New: Ollama models `gemma4:12b-it-q4_K_M` (screen) and `qwen3.5:9b-q4_K_M` (second reader), both through `tnl.llm.governor.Governor`. One new Python dependency: `tzdata` (zone rules for `America/New_York`; `zoneinfo` finds none on this Windows PC, checked 2026-12-01). NumPy is present.

**Spec:** `docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md` (Discovery subsystem; Evaluation; Build order step 2; Verification step 2; Calls I made). Evidence for the design choices: `docs/research/step2-research.md`. Earlier findings: `docs/research/step0-summary.md`, `local-model-benchmark.md`, `step1-summary.md`, `step1-decisions.md`, `step1-intake.md`, `step1-volume-investigation.md`.

## What I checked before writing this

| Check | Result |
|---|---|
| The code Step 2 builds on | `trace.record_batch` and `record_screen_results` exist and refuse non-members; `SCREEN_PURPOSES = ("screen", "second_read", "audit", "rescreen")`; `Governor.call` caches by prompt and serialises calls per backend; the `ollama` cap is unlimited; `bench_screen.KEYED_SYSTEM` and `keyed_schema` are the prompt and schema the step 0 benchmark used |
| What the screen measured in step 0 | Gemma 4 12B: 78–79 of 80 positives, keeps 35–40% of recent papers, 0.60–0.86 s an item at batch 10; one decision in ten flips with the batch neighbours (`local-model-benchmark.md`) |
| Intake volume | 1,470 to 1,670 distinct items on an ordinary weekday by publication date (1,250 on a US holiday), arXiv about 1,080 of them; the figure by first sight is pending (`step1-volume-investigation.md`). The owner accepted this volume on 2026-12-01: the earlier estimate of 3,000 to 6,000 a day is not a target, and nothing in this plan is sized on it |
| Outside evidence | Three research reports, summarised with sources in `step2-research.md` |
| What four weeks of labels can show | Simulated: with a true sensitivity of 0.90 the estimate falls between 0.66 and 1.00 at 15 labels a day (420) and between 0.71 and 0.99 at 20 a day (560); a screen truly at 0.80 still reads ≥ 0.90 in 17% of runs at 20 a day (`step2-research.md`, Calculations) |
| GPU time of a shadow day at 1,600 items | About 2 h 10 min (`step2-research.md`, Calculations) |

Not checked: Ollama token log probabilities on this PC; the request shapes of the Hacker News search API and the GitHub stargazers endpoint; how many real low-attention positives exist for 2018–2024. Each task that depends on one starts with a capture or a count.

## Reviews of this plan

One independent review, on the owner's instruction, after his decisions were written in: Codex (gpt-6.2-sol, high effort, read-only, task `codex-1796116754712-4`, 2026-12-01), on benchmark methodology, statistical validity, temporal leakage, ranking evaluation and backlog recovery. It found 8 blockers, 6 important and 1 minor group. All are answered in this revision; the corrections themselves have had no second review (the owner asked for no review loops), so the task reviews of Tasks 1, 8, 10, 12, 13 and 17 check them on code.

| # | Finding | What changed |
|---|---|---|
| 1 | Submission windows do not reproduce announcement batches; the weekday rule was wrong for Thursday to Friday | The rule follows arXiv's published table (Task 1, `batch_window`); the pools are called reconstructions; Task 11 measures them against real announcements; an unfetchable batch is unassessed |
| 2 | McNemar treats papers of one batch as independent; a missing baseline must not pass | G2's gate test is a batch-level sign-flip test; McNemar is descriptive; G2 is established only when all seven baselines ran |
| 3 | With no observed miss, a day bootstrap can "establish" 1.00 | G3's confidence comes from a bound that allows unseen misses (`sensitivity_lower_bound`); the bootstrap is descriptive; three outcomes; the owner decides on "undetermined" |
| 4 | Catch-up assignment: first start, merged outages, partial runs, a catch-up day colliding with a ranked normal day | Stored and merged outages, a first-start watermark, a closing rule with a recorded gap, cohorts that keep catch-up cycles apart, arXiv's schedule for expected public time (Tasks 1, 13) |
| 5 | Calls could not be attributed to a day or phase; a resumed batch could read a newer text | `llm_calls.tag`, a call id on the result, the exact prompt stored per batch, the model digest in the cache identity (Task 12) |
| 6 | "Counted" phases left out required work; shadow days could include pilot or catch-up days; waiting by deferral would bury the job | Required phases per cycle kind; a terminal outcome for an unanswered item; a roster of post-freeze normal days; the job ends and queues its successor (Tasks 12, 13, 20) |
| 7 | Ranks beyond 50 did not exist; R2's tie rule and the rerun after R1 were loose; revised rules would not take effect | `order_arm` returns a full order; R2 restated; C1 results keyed by rule version (Tasks 1, 3, 6, 11) |
| 8 | `no_interest` still used C2 as a tiebreaker, and C2 shaped the batches | The tiebreaker is removed for that arm; batch membership no longer depends on nominations; R10 is called a ranking-only ablation (Tasks 6, 12) |
| 9 | Unequal follow-up time per year; cases could be added after ranks were seen; the seal could be burnt by a partial run | A 24-month evidence window; rank-blind rules; held-out cases drafted after the freeze; an atomic opening with a manifest (Tasks 7, 10, 11, 22) |
| 10 | Baseline inputs: undated Hacker News points, richer star lookup for cases, a weak old-system comparator | The same lookup for every pool item; the conditioning of the low-attention subset on the two attention signals is reported; the old-system replay gets its trailing seven days where G2 is judged and is called a clustering-only proxy (Tasks 8, 9) |
| 11 | A shared full-text index lets later documents change BM25 scores; first sight is not submission | BM25 is computed over the day or batch alone, live and on the benchmark (Task 4); the dates are named apart (Task 8) |
| 12 | The label frame left out items some arms can list; weights, spill and repeats were loosely ordered; missed items were taken out of the frame | The frame is every candidate; allocation before drawing; precision uses the known list length; recording a miss changes no eligibility (Tasks 17, 19) |
| 13 | R5 replaced the spec's weekly estimate; R7 could promote any of several arms; R10 called retrieval membership "unfamiliar" | R5 reports the spec's estimate and the post-mortem rule; R7 names one challenger at a stricter level; R10's population is "outside the frozen retrieval profile" |
| 14 | The setwise arm had no durable state; two ranking phases shared a write-once rule; partly scored logit days | `rerank_runs`; write-once per arm; a coverage rule for the logit arm (Tasks 14, 16) |
| 15 | Wrong fixture (22 of 40), a pattern that missed "40×", a place beyond the stored 200, an option to change the 20 labels | Corrected (Tasks 2, 10, 16, 21) |

Declined in part: finding 1 asked for pools built from verified historical announcements. No source of historical batch membership was found, so the schedule rule stays, measured and labelled as an approximation. Finding 10 asked for archived Hacker News scores; none is available by script, so today's points stay, labelled, and the error favours the baseline.

A second, separate check fetched the sources of fifteen load-bearing research claims (`step2-research.md`, "Independent check"). It corrected the arXiv announcement schedule and three research statements; none of the corrections removes a design choice.

## Calls I made (correct any of them)

1. **The language models are not scored on the benchmark.** Gemma's training data ends in January 2025, after the held-out years, and Qwen's cutoff is not published. The benchmark tests C1, C2, their combination and the baselines. C3, C5, C6 and the ranking arms are judged on live intake only.
2. **A benchmark "day" is a whole arXiv announcement batch.** For every positive, all arXiv papers of the configured categories in the same announcement batch are fetched, in their first versions (about 1,000 on a weekday, about three times that for a weekend batch). That is the set a live day would have ranked it against. "In the first 50 of its day" then means what it says. The spec's "about 10× random items" is the floor, not the design.
3. **Benchmark positives are arXiv papers of the configured categories.** A positive that first appeared elsewhere (a part announcement, a product page, a venue paper never on arXiv) cannot be replayed by date; it goes on a separate coverage list that the report shows beside the recall figures. See D3.
4. **The benchmark is a second database file** (`server/var/bench/benchmark_v1.db`, same migrations). About 330,000 historical items (330 batches of about 1,000 papers, an assumption) do not belong in the live Inbox, search or item counts.
5. **C3's second pass is a ranking signal, not a second filter.** The spec's "second pass with a different prompt on anything not a clear no; result is the union" cannot add recall: an item the first pass kept stays kept. The strict prompt therefore runs as a signal, and rejects get their second chance from C5 (another model, a fresh batch) and from two more orderings of the first prompt.
6. **C5 re-reads every reject, not 300, while intake stays under 1,500 rejects a day.** At the measured volume a full second read takes about 15 minutes, less than designing and defending a sample. Above 1,500 rejects it falls back to the spec's stratified 300.
7. **C4 (second look by a subscription CLI) and the deep pass are not built.** The spec's step 2 lists C1, C2, C3, C5, C6. Step 2 product code calls only the `ollama` backend.
8. **Only technology-role items are screened.** Problem-role items (questions, recalls, rules) are demand evidence and attention-role items are meters; the screen's question does not fit them.
9. **Several ranking arms run every day; one is the primary arm, named here.** Nothing published says which method ranks well with a 12B model on this criterion. Running the arms side by side costs GPU minutes; choosing after the fact would cost the estimate its meaning, so the gate reads the primary arm only (rule R7).
10. **C6 is evaluated on live intake only.** Triggers that step 1's data can fire: a new version, a sighting by another source, a new inbound link (a release, a Hacker News story, an IETF draft or a Federal Register document that cites the item). Citations from another field, star velocity and part status need sources that are not active.
11. **The old-system replay is a clustering-only proxy.** The old data had no novelty score, so every score is 1. On live intake it clusters over a true 7-day window. On the benchmark it clusters over the trailing seven days (five announcement batches) for the cases criterion G2 judges, and within one batch for the others, where a 7-day pool would multiply the fetch for no gate figure. The report says which.
12. **Attention baselines get 7 days of attention the system does not have.** On the benchmark, stars and Hacker News points are read up to 7 days after an item appears. This favours the baselines. On live intake there is no star data when a list is built, so the star-rank baseline exists on the benchmark only.
13. **Shadow mode collects more than production needs** (three orderings, two prompts, two models, on everything), so that E2, E3 and the ablations can be computed afterwards from stored verdicts without new runs. The budget criterion is judged for both the shadow configuration and the one recommended at the gate.
14. **No Discovery Lab screen beyond one table.** The spec's Lab screens arrive with step 6. Step 2 adds a blind labelling page, one dashboard table, the unscreened backlog on Sources, and channel and rank lines in the trace.
15. **The `tnl label` page of step 0 is not changed.** Shadow labelling is a page of the web app, because its samples come from the database every day.
16. **The spec's "about 5 random rejects a day shown to you" are inside the 20 labels**: 5 that the second reader kept and 6 drawn at random from what both models rejected.
17. **E2 and E3 run after shadow mode, on its labels.** They need labelled items published after the models' cutoffs, and the 60 labels of step 0 hold too few relevant items to compare configurations.

## Decisions, answered by the owner on 2026-12-01

The alternatives, evidence and risks of each are in `docs/research/step2-open-decisions.md`. No acceptance criterion was changed.

| # | Decision | The owner's answer | Where it lives in this plan |
|---|---|---|---|
| D1 | What "held-out recall at 50 a day ≥ 0.80" is measured on | The literal reading: the system without AI at 50 a day. The figure at 300 is a diagnostic only. Retrospective and prospective results are kept apart; retrospective recognition of known breakthroughs is never presented as early discovery; temporal leakage, training-data contamination, future metadata and hindsight are prevented wherever possible | G1; "What the two kinds of result may be called"; "Leakage rules"; Tasks 8, 24 |
| D2 | How "screen sensitivity ≥ 0.90" is judged | 20 labels per active shadow day. The target stays 0.90. A point estimate alone establishes nothing: intervals, sample sizes, relevant counts, weights and the estimated false-pass and false-fail probabilities are reported with it. If the evidence is insufficient after 28 active days, the report says so | G3; Tasks 1, 17, 23, 24 |
| D3 | Which positives the benchmark recall counts | arXiv positives in the gate figure, the inclusive figure reported clearly beside it. No claim of discovery across all source types from arXiv results | G1; Tasks 7, 24 |
| D4 | A discipline with fewer than 5 held-out positives | Reported as unassessed, never as successful. Intervals are reported for every discipline, also those above the minimum | G1; Task 24 |
| D5 | What "beats every baseline (paired test)" means | A statistically significant improvement against each baseline separately, with absolute and relative improvement, effect size, uncertainty and practical significance; the method respects pairing and dependence and is fixed before the held-out results are seen | G2; Task 10 |
| D6 | GPU budget, hours, backlog | 3 hours a day normally and 8 hours during backlog recovery, as configurable starting defaults. Pause, resume and budget changes from the application. Queued work survives a pause or an interruption; no phase is skipped for a budget. Contention with games, Unity and Blender is handled by practical controls and measured on this PC. Publication, announcement, first-available, ingestion and discovery dates are kept apart; a reconstructed list is never presented as a discovery made on its historical date | "Dates"; Tasks 1, 13, 16, 20, 21 |
| D7 | Where E5 runs | Step 2. An early sanity check of extracted claims comes first; no component relies on a claim before it | R11; Tasks 21, 23 |
| D8 | Interest statements | The owner's six areas (Task 4), as provisional prioritisation seeds, not restrictions. The channels that ignore interests stay, and the report measures whether personalisation suppresses valuable unfamiliar items | R10; Tasks 4, 6, 17, 23 |
| D9 | "Low attention" | Under 10 Hacker News points and under 50 stars at 30 days, as operational proxies only. Missing attention data is kept apart from verified zero. The strict no-repository subset is reported separately. Limits and selection bias are documented | Tasks 7, 8, 24 |
| D10 | The lab day | Closes at 12:00 UTC (15:00 in Turkey), configurable (`lab_day_cut_hour`). Publication and announcement delays exclude nothing and must not distort the historical evaluation | Tasks 1, 8 |
| D11 | Parked step 1 findings | The proposed allocation, with a technical debt register (`docs/research/tech-debt-register.md`): finding 19 in Task 19; row 34 and the stale-health finding in step 1's close-out; the rest parked with a justification each | Task 19; the register |
| D12 | The arXiv and bioRxiv intake losses | Step 1's close-out work (`docs/research/step1-intake-corrections.md`). No task of this plan fixes them, and shadow mode does not start before they are done | — |

Inputs still needed: a `github_token` (without it the star-rank baseline cannot run, star counts are recorded as missing, and criterion G2 cannot be established), and your 60 labels on the recent papers (the first prevalence figure and the rubric pilot).

## Inputs still pending from Step 1

| Input | Where it comes from | Plan values that depend on it | If it differs from the working figure |
|---|---|---|---|
| Items a day by first sight | `step1-intake-measure.py` after the 24-hour run | Working figure 1,700 technology items a day and about 2 h 20 min of model time, accepted by the owner on 2026-12-01 as a provisional planning assumption. `lab_gpu_seconds_per_day` 10,800; Call 6's threshold of 1,500 rejects; stratum sizes in Task 17 | Above about 2,200 a day a day's work no longer fits 3 hours: the backlog grows, the warning of Task 13 shows, and D6's budget is reopened. Nothing is skipped. Above 1,500 rejects C5 samples 300 |
| How late items arrive | The same script | The lab day (D10): an item belongs to the day it is first seen, whatever its date | A long tail changes nothing in the estimates; the report states the share seen more than 2 days after publication |
| The arXiv never-seen result, and the step 1 intake corrections | `step1-arxiv-check.py`, last comparison after 2026-12-04; `step1-intake-corrections.md` rows 1 to 6 | Every live estimate is conditional on an item being stored, so the report prints the never-seen share beside each recall figure. The corrections add items to each day: `math.NA` about 30 a day, late-announced papers about 49 per cs announcement (both measured on one day, `step1-volume-investigation.md`), so the working figure of 1,600 technology items may rise to about 1,700 | The corrections are a precondition of Task 21, not work of this plan. A never-seen share above 1% on any checked announcement after they are in (assumption) goes back to step 1 before the shadow clock starts |
| Behaviour after a stop of 2 hours or more, and after days or weeks off | The run's stop and restart; step 1's intake corrections | Task 13's catch-up: each missed day becomes a catch-up day with its own list, worked within the catch-up budget | Whether a source can serve a gap of weeks is step 1's work (the arXiv connector reads back 5 days today). A gap a source leaves is listed in the report for those days |
| Database growth a day | The same script | Step 2 adds about 6 screen rows per item a day (4 Gemma, up to 2 Qwen) and up to 2,200 ranking rows; estimated 15 MB a day (assumption) | No plan value changes; reported in Task 22 |
| Parked finding, row 34: replaying an old rejected record can overwrite an item's current text | `step1-decisions.md`; `tech-debt-register.md` TD-1 | The text a screen reads. Fixed in step 1's close-out (D11). Step 2's own safeguard: every batch stores the hash of the text it read (Task 12) | If step 1 has not fixed it when Task 21 starts, the freeze waits |
| Parked findings, row 36: "Why not?" can call a run coverage for a repository or site it did not read, and does not map arXiv groups (19) | `step1-decisions.md` | The failing stage of a missed item ("source" or "ingest"). Fixed in Task 19 | — |
| Row 36, the rest | `step1-decisions.md`; `tech-debt-register.md` TD-3 to TD-7 | None. The stale-health finding goes to step 1's close-out; the other four stay parked, each with its justification in the register | — |
| Row 35 | `step1-decisions.md` | None: it records a process departure, not a fault | — |
| The owner's 60 labels | `uv run tnl label` | The prevalence of relevant items (the simulation assumes 3%); the rubric wording on the labelling page | If more than about 40 items a day are relevant, a list of 50 cannot hold 80% of them; the report says what Recall@50 can reach |
| `github_token` | `server/var/config.toml` | The star-rank baseline (Task 8) | Without it the baseline is listed as not run |

## Gate review: criteria fixed before any measurement

The four criteria are the spec's, unchanged. This section fixes how each is computed, so that no reading is chosen after a result is seen. A change to this section after Task 11 starts is recorded in the report with its date and reason.

| # | Criterion (spec) | Computed as |
|---|---|---|
| G1 | Held-out recall at 50 candidates a day ≥ 0.80 overall, ≥ 0.60 on the low-attention subset, no discipline below 0.50 | System `no_ai` with the configuration frozen after E1. A positive counts when its rank in its day's pool is ≤ 50 (≤ 300 under D1's alternative). Held-out set, opened once (Task 24). Point estimates decide; Wilson 95% intervals are printed. A discipline with fewer than 5 held-out positives is reported as unassessed, never as passed; every discipline's figure carries its count and interval (D4) |
| G2 | Beats every baseline, including the old system's replay, on low-attention recall (paired test) | Held-out low-attention positives. Baselines: random, recency, star rank, Hacker News score, venue prior, embedding similarity, old-system replay. Fixed now, before any held-out result exists. Papers of one announcement batch compete for the same 50 places, so the unit of the test is the batch: for each baseline, d = the positives the system has in the first 50 of a batch minus the positives the baseline has. **Gate test:** an exact one-sided sign-flip (randomisation) test on the batch differences at 0.05 for that baseline alone (every sign pattern up to 20 batches with d ≠ 0, else 100,000 seeded draws). It assumes batches are independent of each other and that under no difference d is symmetric about 0; with one positive per batch it equals the exact McNemar test. Fewer than 5 batches with d ≠ 0 cannot reach 0.05: G2 is then not established against that baseline. The claim is a conjunction, so each test stands at its own level (the intersection–union principle; no source for it was verified, see `step2-research.md`); Holm-corrected values are printed for reference. **Described beside it:** the paper-level McNemar value; the absolute difference in recall; the relative improvement; the matched-pairs odds ratio (wins ÷ losses: infinite with wins and no loss, undefined with no discordant pair); a bootstrap 95% interval of the difference over batches (10,000 resamples, seed 0); the difference as extra positives per 100. The low-attention subset is defined by the two signals the star and Hacker News baselines rank by, so those two comparisons are also printed on all held-out positives. **Established only when all seven baselines were run and each is beaten.** A baseline that could not be run (no `github_token`) leaves G2 not established |
| G3 | Prospective screen sensitivity ≥ 0.90 on the owner's labels | The screen as the primary arm uses it: kept (yes or maybe) in at least one of the three inclusive Gemma passes, over screenable items. Stratified estimate over the 28 counted days, 20 judgments a day (539 fresh labels and 21 blind repeats), "uncertain" counted as not relevant. Always printed together, never the estimate alone: the same estimate with "uncertain" as relevant; the single-pass figure; `stratum_table` (sizes, labels, relevant labels, weights); the confirmed misses; a one-sided 95% lower bound and the matching upper bound that allow for misses nobody sampled (`sensitivity_lower_bound`: per stratum an exact binomial bound on the share of missed and of kept relevant items, Bonferroni over the strata; defined also with no observed miss or no relevant label); the day-bootstrap interval as a description only; and `operating_characteristics`, with the error rates of the point reading and of the bound given separately. Three outcomes: **established** (lower bound ≥ 0.90), **refuted** (upper bound < 0.90), **undetermined** (anything else; the point reading is stated). 560 judgments will most likely end undetermined. Then the report says "not established after 28 active days", and the owner decides at the gate review, with these numbers, whether to extend the audit, iterate, or go on at a stated risk. A point reading alone never opens step 3 |
| G4 | Runs within the measured daily budget on this PC | For each counted day: the model seconds of its whole cycle, from `llm_calls` rows tagged with that day (cache hits and refusals cost nothing and are not counted). Met when the maximum is ≤ `lab_gpu_seconds_per_day` (10,800, D6), so that a day's work fits a day's budget and no backlog builds in normal running; every backlog after an outage returned to zero; and no call went to a backend other than `ollama`. The same sum is computed for the configuration recommended at the gate |

Reported, not gating: precision at 10 and at 50 and estimated Recall@10 and Recall@50 of every arm with intervals; recall of your top picks; publication-to-marker elapsed time on the benchmark (not a lead time: nothing was discovered there) (the earliest of a Hacker News story that reached 100 points and the first revision of a Wikipedia article, right-censored when neither exists; the outlet panel cannot be rebuilt for past dates); ablation of each channel; flip rate between orderings; C6 re-entries; the agreement of your blind repeats.

Rules fixed now:

- **R1 (E1, spec).** A channel without AI is kept if it adds ≥ 10% unique recall on the development set or reaches ≥ 0.5 recall on its low-attention subset. Unique recall of a channel = positives in its first 50 that no other channel has in its first 50, divided by all positives.
- **R2 (E1).** `no_ai` is one of four fixed configurations: quotas (C1, C2K, C2V) of (20, 15, 15), (30, 10, 10), (10, 20, 20), or rank fusion. Fusion is frozen only if its development recall at 50 exceeds the best quota configuration's by 3 or more positives. Otherwise the quota configuration with the highest recall is frozen; among equals the order above decides. If R1 drops a channel, its quota goes to the fill, the four are run again without it, and this rule is applied to that second run. The frozen configuration's development run is recorded under the name `no_ai`. The primary arm's three quotas follow the winner: (10, 5, 5), (12, 4, 4), (6, 7, 7), or (10, 5, 5) when fusion wins. G1 is judged at 50 only.
- **R3 (E2, spec).** The largest batch size within 3 points of single-item sensitivity.
- **R4 (E3, spec).** The cheapest configuration with sensitivity ≥ 0.90 at a pass rate ≤ 15%; if none, the union, and the volume is accepted.
- **R5 (E4, spec).** Two things are reported. The spec's rule as written: per stratum and week, the weighted miss estimate (confirmed misses × stratum size ÷ labels, with the second reader's real sampling fraction on a day it read a sample) and whether it is ≥ 1. At this audit rate one confirmed miss puts the estimate far above 1, so the rule fires on any confirmed miss and cannot see a stratum where no miss was sampled; the report says so. And the consequence: every confirmed miss gets a post-mortem (Task 19), and a rule or channel is proposed for every stratum whose estimate is ≥ 1 in any week, tested on the development set, applied only after the gate.
- **R6 (E5, spec).** Full text is fetched only if it adds ≥ 15 points of correct claims; automatic comparison only for task classes ≥ 90% correct.
- **R7.** At most one arm can replace the primary one, and the choice is fixed before any label is opened: the challenger is the arm among `no_interest`, `rrf`, `screen_only`, `logit`, `setwise` with the highest precision at 50 over the days on which both it and the primary arm were computed. It replaces the primary arm for step 3 only if it was computed on at least 25 of the 28 days and the day-paired bootstrap interval of the difference at the 99% level (0.05 shared among five challengers) excludes 0. It then needs two more labelled weeks before any claim is made for it.
- **R8.** The shadow clock restarts at day 1 when a prompt, a model digest, the rule version, the interest file, a quota or the sample design changes. A fix that changes no stored verdict or list does not restart it; it is listed in the report.
- **R9.** Blind repeats: raw agreement below 0.80 (assumption) is printed at the top of the report as a warning on every label-based figure.
- **R10 (personalisation).** The arm `no_interest` is the primary arm with C2's places given to the other channels and no C2 rank used anywhere in it. Both arms share the same screen verdicts, so this is a ranking-only ablation, not a test of an interest-free system. The population is the relevant items outside the frozen retrieval profile (in neither C2 list's first `c2_top`); that is a proxy for "unfamiliar", and the report says so. If the primary arm's estimated recall of that population is lower than `no_interest`'s, with a day-paired bootstrap 95% interval that excludes 0, the report states that personalisation suppresses items outside the profile and proposes a smaller C2 quota for step 3. The same comparison is printed for precision at 50.
- **R11 (extracted claims).** No ranking arm, estimate or gate figure of Step 2 reads an extracted claim. Before the freeze the owner checks 30 claims from the pilot days (Task 21). Below 21 correct of 30 (assumption), claims are marked "unverified" wherever they are shown until E5 is done.
- **What opens step 3** (owner, 2026-12-01). Step 3 opens only when G1 and G4 are met, G2 is established and G3 is established. A G3 that ends undetermined, or a G2 that is not established, never opens step 3 by itself, whatever the point readings are: the report states the uncertainty, and the owner decides at the gate review whether to extend the audit, iterate, or go on at a stated risk. No task of this plan, and no session executing it, starts step 3 work on its own.
- **If the gate fails** (spec). A fail is G1 or G4 not met, or G3 refuted. G2 not established and G3 undetermined are not fails; they wait for the owner's decision under the rule above. On a fail, channels are iterated on the development set only; if no configuration reaches the low-attention target, the report says so with the numbers and proposes a narrower scope.

### What the two kinds of result may be called

- **Retrospective (the benchmark).** "Retrospective recognition under point-in-time inputs." It covers C1, C2 and the baselines only, on arXiv papers only. Its cases were chosen with hindsight. It is never called early discovery, and never evidence that the system would have found these items first.
- **Prospective (shadow mode).** "Prospective performance on live intake, on the owner's labels." It is the only evidence about the screen, the ranking arms, C5 and C6.
- The report keeps the two in separate parts and never combines them into one figure. A statement about discovery in general, across source types, is not made from either.

### Leakage rules for the benchmark

1. **Texts.** First versions only. A pool item stores its v1 title, v1 abstract, primary category and v1 submission time, and nothing else from the source: no journal reference, DOI, comment, later version, later cross-list or citation count.
2. **No input from the future.** No system input is dated after the item's announcement batch. Attention is read by the attention baselines only, with their declared 7-day lag.
3. **No language model scores a benchmark item** (Call 1). The embedding model was trained on text that may include papers of 2018–2022; it ranks by similarity to interest text, not by importance, and the report names this as a risk that was not removed for C2V and the embedding baseline.
4. **Tuning uses development cases only**: the rule table, the quotas, the interest wording, the venue prior. The held-out set is scored once.
5. **Hindsight that cannot be removed is stated, not hidden**: positives were chosen because they later mattered; the rule table and the interest statements were written in 2026 by an author who knows what followed. The benchmark recall without C2 is printed beside the full figure, to show how much rests on today's interests.
6. **Negatives are the whole reconstructed batch**, not a hand-picked set. No case is added to a set after a run on that set; a pool paper that looks like a positive stays an unlabelled pool member.
7. **Keyword scores use the batch alone.** BM25 document frequencies are computed over the items of the day or batch being ranked, never over an index that holds later documents (Task 4).
8. **Cases are ascertained blind to ranks**, with one evidence window for every year (Task 7). The held-out cases are drafted only after the configuration without AI is frozen (Task 22).

### Dates

| Date | Meaning | Where |
|---|---|---|
| Publication | The source's own date: for arXiv the v1 submission time | `items.published_at` |
| Announcement | When the source made it public. The arXiv API does not give it; it is unknown until step 1's late-paper correction records it, and is never inferred silently | — |
| First available | When the item could first have been read from the source. Unknown; first sight is its upper bound | — |
| Ingestion | When this system first stored it | `items.first_seen_at` |
| Discovery | When a list holding the item was built | `rankings.built_at` |

A list for a catch-up day, and every benchmark list, is a **reconstruction**: its items carry `day_basis = "published"`, it is shown as "reconstructed list for <day>, built <date>", and it is never reported as a discovery made on that day. Lead time on live intake counts from `built_at`.

## Global Constraints

Step 1's constraints stand (`docs/superpowers/plans/2026-11-30-step1-spine-and-intake.md`, Global Constraints). Repeated or added here:

- CPython 3.13.18, `uv` only. One process, one live SQLite file, `127.0.0.1` only. Every connection through `tnl.db.Database`.
- No pay-per-token billing. Product code calls a model only through `Governor.call`, and only the `ollama` backend. No Claude, Codex or Antigravity call is made by the app in Step 2.
- Nothing is discarded or overwritten: no item, text, trace row, screen result, nomination, ranking, sample or label. A label change appends a row. An id the model did not answer is never recorded as "no".
- No single channel, score or threshold removes an item: every screened-out item stays eligible through C1, C2, C5 and C6.
- A budget never removes work. At the GPU budget the cycle waits and resumes; no phase is skipped or shortened and no item dropped because of budget, volume or age. A backlog is shown with its size and the estimated time to clear it.
- Dates are never mixed (see "Dates"): publication, ingestion and discovery are separate fields, and a reconstructed list is labelled as one everywhere it appears.
- Wording of results follows "What the two kinds of result may be called". No report sentence claims more than its part allows.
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
  lab/control.py       pause, resume and budgets set from the application; free GPU memory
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

Modified: `db/models.py`, `config.py`, `cli.py`, `runtime.py`, `search.py`, `embed.py`, `trace.py`, `llm/ollama.py`, `api/app.py`, `api/schemas.py`, `api/routes_sources.py`, `api/routes_trace.py`, and the web Sources and Trace views.

---

## Phase A — Foundations and the channels without AI

### Task 1: Schema, settings and the lab configuration

**Files:**
- Create: `server/src/tnl/migrations/versions/0002_lab.py`, `server/src/tnl/lab/__init__.py`, `server/src/tnl/lab/config.py`, `server/src/tnl/lab/days.py`, `server/tests/lab/__init__.py`, `server/tests/lab/test_config.py`, `server/tests/lab/test_days.py`, `server/tests/db/test_migration_0002.py`
- Modify: `server/src/tnl/db/models.py`, `server/src/tnl/config.py`, `server/tests/test_config.py`, `server/pyproject.toml` (add `tzdata`)

**Interfaces:**
- Produces, tables (all timestamps `UtcDateTime`, JSON columns `Json`):

```
item_features    item_id PK FK, lab_day Date, cohort int, day_basis, discipline, text_chars int, screenable bool, computed_at
rule_hits        item_id FK, rules_version, groups Json, hits Json, score int, nominates bool   PK(item_id, rules_version)
nominations      id, item_id FK, lab_day, channel, score float, rank int|null, detail Json, version, created_at
                 UNIQUE(item_id, lab_day, channel, version)
lab_cycles       lab_day, cohort int, kind, config_hash, state, phases Json, model_seconds float, started_at, finished_at|null   PK(lab_day, cohort)
rankings         id, lab_day, cohort int, arm, item_id FK, rank int, score float, slot str|null, built_at   UNIQUE(lab_day, cohort, arm, item_id)
lab_control      id PK (one row), paused bool, pause_reason|null, paused_until|null, gpu_seconds_per_day int|null,
                 catchup_gpu_seconds_per_day int|null, updated_at        # null budget = the setting's value
                 started_at|null                                          # the lab's first enabled cycle
lab_outages      id, start, end, caught_up_at|null, gap_note|null
screen_unresolved batch_id FK, item_id FK, attempts int, at   PK(batch_id, item_id)
rerank_runs      lab_day, cohort int, arm, state Json, calls int, failed int, finished_at|null   PK(lab_day, cohort, arm)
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
  New nullable columns: `screen_batches.lab_day Date`, `screen_batches.cohort int`, `screen_batches.pass_no int` (server default 1), `screen_batches.payload` (the exact prompt, zlib), `screen_batch_items.text_hash str`, `llm_calls.tag str`. Cohort 0 is normal running; a catch-up cohort is its outage's id.
  Constants in `models.py`: `CHANNELS = ("C1", "C2K", "C2V", "C2N", "C3", "C5", "C6")`, `CYCLE_STATES = ("running", "waiting", "done", "partial", "blocked")`, `CYCLE_KINDS = ("normal", "catchup")`, `DAY_BASES = ("first_seen", "published")`, `STRATA = ("S1", "S2", "S3", "S4", "S5", "S6")`, `CASE_SETS = ("v1_dev", "v1_holdout", "missed")`.
- Produces, settings (defaults): `lab_enabled: bool = False`, `screen_model: str = "gemma4:12b-it-q4_K_M"`, `reader_model: str = "qwen3.5:9b-q4_K_M"`, `ollama_url: str = "http://127.0.0.1:11434"`, `lab_day_cut_hour: int = 12` (UTC), `lab_gpu_seconds_per_day: int = 10800`, `lab_catchup_gpu_seconds_per_day: int = 28800`, `lab_outage_hours: int = 30`, `lab_min_free_vram_mb: int = 10000`. The two budgets are starting defaults; the application can change them (`lab_control`, Task 13), `lab_hours: tuple[int, int] | None = None`.
- Produces:

```python
# lab/days.py
def lab_day_of(at: datetime, *, cut_hour: int) -> date      # the UTC date on which the item's window starts
def window_of(day: date, *, cut_hour: int) -> tuple[datetime, datetime]   # [start, end), 24 hours, starting on `day` at cut_hour
@dataclass(frozen=True)
class Outage: id: int; start: datetime; end: datetime; caught_up_at: datetime | None
def outages(s: Session, *, min_hours: int) -> list[Outage]                 # detected, merged and stored in lab_outages
@dataclass(frozen=True)
class BatchWindow: start: datetime; end: datetime; announced: date       # arXiv submissions in [start, end) are announced together
def batch_window(submitted_at: datetime) -> BatchWindow
def expected_public_at(source_key: str, published_at: datetime) -> datetime
def lab_day_for(source_key: str, first_seen_at: datetime, published_at: datetime | None, outages: Sequence[Outage], *,
                cut_hour: int) -> tuple[date, int, str]                    # day, cohort, day basis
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
    sample: Mapping[str, int] = {"S1": 2, "S2": 2, "S3": 2, "S4": 3, "S5": 5, "S6": 6}
    repeat_from_day: int = 8; repeat_delay_days: int = 7
    seed: int = 20261201; cut_hour: int = 12
def default_config(settings: Settings, *, digests: Mapping[str, str], interests_version: str,
                   prompt_hashes: Mapping[str, str]) -> LabConfig        # the values above; mapping fields are read-only
def config_hash(config: LabConfig) -> str                    # SHA-256 of the canonical JSON, first 16 hex
def write_frozen(config: LabConfig, path: Path) -> None      # refuses to overwrite an existing file
def read_frozen(path: Path) -> LabConfig | None
FROZEN_PATH: Path                                            # server/bench/shadow_v1/config.json
```

Sources of the defaults: batch 10 and three orderings (`local-model-benchmark.md`); list of 50 (spec, Call 5); 13 outside the interest profile = a quarter of 50, rounded up (spec, Call 3); sample 2/2/2/3/5/6, 20 a day (the owner's answer to D2; `step2-research.md`, design C); every other number is an assumption fixed here and frozen in Task 21.

Lab days after downtime. `batch_window` follows arXiv's published schedule (checked on its availability page, 2026-12-01): submissions from 14:00 US Eastern on Monday to 14:00 on Tuesday are announced on Tuesday at 20:00, and likewise for Wednesday and Thursday; Thursday 14:00 to Friday 14:00 is announced on Sunday; Friday 14:00 to Monday 14:00 on Monday. Holidays are not modelled. `expected_public_at` is, for arXiv, 20:00 Eastern on that announcement date, and the publication time itself for every other source.

An outage is a stretch longer than `lab_outage_hours`, after the lab's first enabled cycle, in which no source run finished except runs closed as interrupted. An item first seen between an outage's end and its catch-up, whose expected public time lies inside the outage, belongs to the lab day of that time, in the outage's cohort, with `day_basis = "published"`. Every other item belongs to the lab day of its first sight, cohort 0, `day_basis = "first_seen"`; that includes a paper submitted before the outage and first seen after it, whose real announcement the data cannot tell, and the count of such items is shown per outage. So a PC that was off for 14 days produces 14 catch-up days, each with its own list of 50, and not one day of 24,000 items. Task 13 says when an outage is caught up. The 30 hours and the 8-hour catch-up budget are assumptions (D6).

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
    off = Outage(1, datetime(2026, 12, 1, 8, tzinfo=UTC), datetime(2026, 12, 15, 8, tzinfo=UTC), None)
    seen, published = datetime(2026, 12, 15, 10, tzinfo=UTC), datetime(2026, 12, 7, 9, tzinfo=UTC)
    assert lab_day_for("ietf_drafts", seen, published, [off], cut_hour=12) == (date(2026, 12, 6), 1, "published")
def test_arxiv_item_takes_the_day_of_its_expected_announcement(): ...        # submitted Thu 16:00 Eastern -> public Sunday 20:00
def test_friday_evening_and_sunday_submissions_share_one_batch(): ...        # both announced on the Monday
def test_thursday_evening_submission_is_announced_on_sunday(): ...
def test_batch_cutoff_follows_daylight_saving(): ...                        # 14:00 Eastern is 18:00 UTC in July and 19:00 UTC in January
def test_two_outages_before_a_catch_up_are_merged_into_one(db): ...
def test_no_outage_is_detected_before_the_lab_first_ran(db): ...
def test_runs_closed_as_interrupted_do_not_end_an_outage(db): ...
def test_item_published_before_the_outage_stays_on_the_day_it_was_seen(): ...     # kind "normal"
def test_item_without_a_publication_time_stays_on_the_day_it_was_seen(): ...
def test_item_seen_after_the_catch_up_ended_is_normal(): ...
def test_outage_is_a_gap_with_no_finished_run_longer_than_the_setting(db): ...   # 29 h: none; 31 h: one
def test_outage_is_caught_up_only_when_every_cursor_source_has_completed_a_run(db): ...
def test_config_hash_changes_with_any_field(): ...             # one quota changed -> another hash
def test_config_hash_ignores_mapping_order(): ...
def test_frozen_file_is_never_overwritten(tmp_path): ...
def test_sample_sizes_add_up_to_20():
    assert sum(LabConfig(screen_model="a", reader_model="b", digests={}).sample.values()) == 20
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

```python
PATTERNS = {   # compiled with re.IGNORECASE unless marked
    "ratio": [r"\b\d+(?:\.\d+)?\s?(?:x\b|×)", r"\b\d+(?:\.\d+)?[- ]fold\b",
              r"\b(?:one|two|three|four|five|six|several|\d+)\s+orders? of magnitude\b"],
    "percent": [r"\b\d+(?:\.\d+)?\s?%\s+(?:less|lower|fewer|smaller|faster|higher|better|cheaper|reduction|improvement|savings?)\b",
                r"\b(?:reduc\w+|cut\w*|lower\w*|improv\w+|sav\w+|shrink\w*)\b[^.]{0,60}?\bby\s+\d+(?:\.\d+)?\s?%"],
    "unit": [r"\b\d+(?:\.\d+)?\s?(?:nW|µW|uW|mW|nJ|µJ|uJ|mJ|kB|MB|µs|us|ms|µA|uA|mA|fps|mm2|mm²)(?![A-Za-z])",   # case-sensitive
             r"(?:\$|USD\s?)\d"],
    "hardware": [r"\b(?:microcontrollers?|MCUs?|Cortex-M\d*\+?|ESP32|ESP8266|STM32|nRF5\d+|RP2040|Raspberry Pi|Arduino|RISC-V|FPGAs?|CPU-only"
                 r"|single GPU|commodity hardware|smartphones?|battery-powered|batteryless|energy[- ]harvesting|wearables?|edge devices?|embedded)\b"],
    "availability": [r"\b(?:low[- ]cost|off[- ]the[- ]shelf|commercially available|open[- ]sourced?|open hardware|we release|publicly available"
                     r"|mass[- ]produc\w+|inexpensive)\b"],
    "first": [r"\bfor the first time\b", r"\bfirst (?:demonstration|implementation|realization|realisation|report)\b",
              r"\bto (?:the best of )?our knowledge,? (?:this is )?the first\b", r"\bpreviously (?:impossible|infeasible|impractical)\b"],
}
```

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
                     outages: Sequence[Outage] = (), day_of: Callable[[Item], date] | None = None) -> int   # rows written; an existing row is kept
```

Rules:
- `screen_text` uses `latest_text` when it is set, else `body`, whitespace collapsed, cut to `body_chars`.
- C1 results are stored per rule version in `rule_hits` (`store_rule_hits(s, item_ids, *, now) -> int`), so a new `RULES_VERSION` adds rows and never reuses old ones. Features hold nothing that depends on the rule version except the discipline, which reads the hardware group of the version in force when the row is written.
- `screenable` = the item's first source has role `technology` and title plus text has at least `min_text_chars` characters.
- A feature row carries the item's lab day and its `day_basis`: `first_seen` for a normal day, `published` for a catch-up day (from `lab_day_for`). The benchmark passes `day_of`, which returns the announcement date of the item's batch (Task 8), and every benchmark row has `day_basis = "published"`.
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
- Modify: `server/src/tnl/search.py` (add `bm25_order`), `server/src/tnl/embed.py` (add `vectors_of`), `server/tests/test_search.py`, `server/tests/test_embed.py`

**Interfaces:**
- Produces:

```python
# search.py
def bm25_order(texts: Mapping[int, str], query: str, *, k1: float = 1.2, b: float = 0.75) -> list[int]   # ids sharing a term with the query, best first; statistics from `texts` alone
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
- Per statement, the vector rank of an item is its place by cosine among `item_ids` (items with no vector have none); the keyword rank is its place in `bm25_order` over the screening texts of `item_ids` alone, so document frequencies come from that day or batch and no later document changes a score (leakage rule 7). An item's rank in each list is its best rank over the statements, with the statement that gave it.
- `need_scores`: for each item, the highest cosine to any problem-role item first seen in the last `window_days`, and that item's id. Live intake only; the benchmark has no problem items.
- `interests.toml`, the owner's six areas (D8), editable until the freeze:

```toml
[[interest]]
key = "edge_ai"
text = "Embedded intelligence, TinyML and edge AI: machine learning inference and learning on microcontrollers and small edge hardware, model compression, quantization, on-device learning"
[[interest]]
key = "low_power_iot"
text = "Low-power systems, IoT and energy harvesting: ultra-low-power and battery-free devices, wireless sensor networks, power management, intermittent computing"
[[interest]]
key = "sensing_electronics"
text = "Sensing technologies and electronics: new sensors, analog front ends, integrated circuits, modules and components that become available"
[[interest]]
key = "robotics_control"
text = "Robotics, automation and control systems: actuators, motion control, perception for robots, industrial automation"
[[interest]]
key = "computing_software"
text = "Emerging computing architectures and software capabilities: new processors and accelerators, in-memory and neuromorphic computing, compilers, runtimes and tools that make new things practical"
[[interest]]
key = "enabling_tech"
text = "Emerging enabling technologies: novel materials, manufacturing methods, and applications of a technique from one field in another"
```

The six areas are the owner's (D8), worded here as retrieval text. They are provisional prioritisation seeds, not restrictions: C2 holds 10 of the 50 places, C1 and the screen never read them, 13 places are kept for items outside them, and rule R10 measures whether they suppress unfamiliar items.

- [ ] **Step 1: Write the failing tests.**

```python
def test_bm25_statistics_come_from_the_given_texts_only(): ...   # the same texts give the same order whatever else the database holds
def test_bm25_orders_2000_texts_in_under_a_second(): ...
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
- [ ] **Step 3: Implement.** `bm25_order` tokenises with the pattern `search.py` already uses and needs no index; cosine is a matrix product on the unit vectors.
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
def day_items(s: Session, day: date, cohort: int = 0) -> list[int]           # technology items whose feature row carries this lab day and cohort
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
ARMS = ("primary", "no_interest", "rrf", "no_ai", "screen_only", "logit", "setwise", "random", "recency", "embedding", "hn", "old_system")
def order_arm(arm: str, signals: Sequence[Signals], *, config: LabConfig, seed: int,
              setwise: Sequence[int] | None = None) -> list[tuple[int, float, str | None]] | None   # None = cannot be computed
```

Rules:
- `screen_score` = mean of `VERDICT_VALUE` over the inclusive passes + 0.5 × the strict verdict's value (0 when no strict pass ran). Range 0 to 1.5.
- Lists: `C3` = kept items by `screen_score`, then `c1_score`, then the better C2 rank, then id. `C1` = nominated items by `c1_score`, then `screen_score`, then id. `C2K`, `C2V` by rank. `C6` = re-entered items by `screen_score`.
- `quota_order`: rounds over the channels in the order of `quotas`; in each round a channel with quota left places its best item not yet placed. A channel whose list ends gives its unused places to the fill. The fill takes from `rrf_order` of all lists. If fewer than `min_outside` placed items are in `outside`, fill places and then C2 places are replaced from the bottom by the best unplaced `outside` items of `C3`, then `C1`. The slot is the channel name, `"fill"` or `"outside"`.
- Arms: `primary` = `quota_order` with `config.quotas`. `no_interest` = the same with the `C2K` and `C2V` quotas set to 0 (their places go to the fill, which is then fused over C3, C1 and C6 only) and no outside-interest rule; it reads no interest statement. `rrf` = `rrf_order` of the five lists. `no_ai` = `config.no_ai_quotas` over C1, C2K, C2V (rank fusion when `None`), using no screen verdict anywhere. `screen_only` = the `C3` list. `logit` = kept items by `logit`; `None` when no item has one. `setwise` = the given order, then the primary order for the rest; `None` when not given. `random` = a shuffle by seed. `recency` = latest `first_seen_at` first. `embedding` = the `C2V` list. `hn` = by `hn_points`, items with none last in seeded random order. `old_system` = by `cluster_heat`, likewise.
- `order_arm` returns every candidate: the first `list_size` places as above, then a fixed continuation (the remaining items in `rrf_order` of the arm's lists, then the items in no list by seeded shuffle). Places beyond 50 exist as a diagnostic only.
- In `no_interest` the C3 and C1 lists break ties without any C2 rank.
- When fewer than `min_outside` outside items exist, or no replaceable place is left, the list keeps what it has and the shortfall is returned and recorded with the day's cycle.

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
def test_no_interest_arm_is_the_same_whatever_the_interest_ranks_are(): ...
def test_order_arm_returns_every_candidate_once(): ...       # 300 candidates -> 300 places, the first 50 by quotas
def test_outside_floor_shortfall_is_reported_not_raised(): ...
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
- One evidence window for every year: the evidence must be dated within 24 months of the first version, so that a paper of 2018 and one of 2024 have the same time to qualify. `overlooked` needs later evidence by definition; those cases are reported as their own group, and the held-out years can hold few of them.
- Categories: breakthrough; overlooked (recognised more than two years after it appeared); niche (important inside one small field); constraint-removing (a large drop in power, memory, cost, size or latency, or something newly possible on cheap hardware); commercial (a company or product was built on it).
- Controls: incremental (a benchmark gain with no later use), failed hype (wide attention, then no use), popular but irrelevant (attention with no technical advance).
- Low attention is computed, never asserted: fewer than 10 Hacker News points and fewer than 50 stars 30 days after the first version (D9). These two numbers are operational proxies. They do not measure awareness or adoption: a paper can be well known in its field with no story and no repository, and both proxies favour software.
- Each attention signal is stored with its status: `observed` (a value was read), `zero_verified` (the query succeeded and found nothing), `none_known` (no repository is named anywhere we looked; absence cannot be verified) or `missing` (the query could not be made, for example no token). `low_attention` is unknown, not true, when a needed signal is `missing`. The strict subset (no repository known, and Hacker News under 10 with status `observed` or `zero_verified`) is reported separately.
- Known limits, repeated in the report: Hacker News points are today's, not the day-30 value; removed stars are invisible; a repository that was never linked from the paper is not found; and "low attention" positives can only be ones that someone later noticed, so the subset is biased toward late recognition.
- Targets: 150 positives, 80 in 2018–2022 and 70 in 2023–2024; at least 35 and 30 of them low-attention; at least 5 per discipline in the held-out years; 60 controls, 20 per kind, 12 development and 8 held-out each. A shortfall is reported with its count; the set is not padded with weaker cases.
- A positive that is not an arXiv paper goes to `coverage.jsonl` with its first-appearance date and source.
- Who decides: the lead drafts with evidence; a model of another provider labels the mixed, shuffled list blind from the first-version text and these rules; the owner settles every disagreement.
- Blind to ranks: nobody who drafts, labels or settles a case has seen any system's rank for it. The development cases are final before the first benchmark run. The held-out cases are drafted only after the configuration without AI is frozen, and nothing is run on them before the single opening. No case is added to a set after a run on that set.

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
# BatchWindow and batch_window come from lab/days.py (Task 1)
async def fetch_batch_pool(fetcher: Fetcher, window: BatchWindow, groups: Mapping[str, tuple[str, ...]]) -> list[dict[str, Any]]
def store_pool(db: Database, window: BatchWindow, rows: Sequence[dict[str, Any]], *, now: datetime) -> int
async def fetch_hn_points(fetcher: Fetcher, start: date, days: int) -> dict[str, float] | None   # arXiv id -> points of stories posted in the window; None when the query failed
async def fetch_stars(fetcher: Fetcher, repo: str, start: date, days: int) -> Signal     # status "missing" without a token
async def fetch_wikipedia_created(fetcher: Fetcher, title: str) -> date | None
@dataclass(frozen=True)
class Signal: value: float | None; status: str             # "observed" | "zero_verified" | "none_known" | "missing"
def set_attention(s: Session, case_key: str, *, hn_30d: Signal, stars_30d: Signal, repo: str | None) -> tuple[bool | None, bool | None]   # low attention, strict subset
```

Rules:
- A pool is an arXiv announcement batch as `batch_window` reconstructs it. It is a reconstruction, not a record: moderation holds and holidays move papers between batches, and no public record of historical batch membership was found. Task 11 measures how well the rule reproduces real announcements. A case whose batch cannot be fetched completely is unassessed and counted as such. One `submittedDate:[<start> TO <end>]` query per configured category group (`max_results=2000`), further pages while `totalResults` exceeds the entries returned, duplicates removed by base id. A paper matches by its categories as arXiv lists them today, so a later cross-list can add a paper to a pool; that only enlarges the pool. Rows whose version is above 1 are fetched again as `v1`. Every stored text is a first version; only the fields of leakage rule 1 are kept. The submission time is `published_at`; `first_seen_at` is the fetch time and no benchmark system reads it; the lab day is the batch's announcement date.
- Pools are stored in `BENCH_DB` through `store_page` under the `arxiv` source, so identifiers and embeddings work as in live intake. The live database is never written by this module.
- Hacker News: stories whose URL holds `arxiv.org`, posted within the window, read from the Algolia search API by posting time. The window is anchored to the announcement date. Points are today's, not the value at the end of the window; a story can only have gained points since, so the error favours the baseline.
- Stars: for every pool item alike, only repositories named in the item's own first-version text; the count is the stars whose timestamp falls within 7 days of the announcement. (The field's name is taken from the capture of step 1; the documentation read on 2026-12-01 says only "a timestamp of when the star was created".) A case's `repo` field serves the low-attention flag only, never a baseline.
- Estimated work (assumptions: 210 case batches, 120 trailing batches for the old-system replay of Task 9, about 1,000 papers a batch, 40% with a later version): about 2,000 arXiv requests for pools and 2,600 for first versions, about 3 hours 50 minutes at 3 seconds a request; 330 Hacker News requests. Embedding about 330,000 items at 67 ms takes about 6 hours on the CPU.

- [ ] **Step 1: Capture one real answer per endpoint** with `uv run tnl fetch --out tests/benchmark/fixtures/<name> "<url>"` (5 requests: arXiv's availability page `https://info.arxiv.org/help/availability.html` for the announcement schedule, an arXiv `id_list` with two `v1` ids, an arXiv day query for one group with `max_results=5`, one Algolia query, one MediaWiki revisions query; the stargazers capture needs `github_token` and is skipped without it). Write down each URL in the fixtures' `README.md`.
- [ ] **Step 2: Write the failing tests** against the captures.

```python
def test_first_version_text_is_taken_not_the_latest(): ...   # the fixture's v1 title differs from its latest
def test_day_pool_reads_further_pages_when_the_total_is_larger(): ...
def test_pool_row_above_version_1_is_refetched_as_v1(): ...
def test_arxiv_error_entry_fails_the_fetch(): ...            # HTTP 200 with an error document is not an empty day
def test_pool_is_stored_in_the_benchmark_database_only(tmp_path): ...
def test_hn_points_are_summed_per_arxiv_id(): ...
def test_wikipedia_missing_page_is_none(): ...
def test_low_attention_true_below_both_thresholds(): ...     # 9 points, 49 stars -> True; 10 points -> False
def test_pool_row_keeps_only_v1_title_abstract_primary_category_and_submission_time(): ...   # leakage rule 1
def test_pool_is_deduplicated_by_base_id(): ...
def test_case_repository_is_never_used_by_a_baseline(): ...
def test_failed_star_query_is_missing_and_no_story_is_zero_verified(): ...
def test_strict_subset_needs_no_known_repository(): ...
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

The old task's selection after clustering (its ordering and its cap on clusters) is ported from `Backend/app/agents/trend_tasks.py` as it stands, read before porting, with its tests. For every case criterion G2 judges (held-out low-attention positives) the replay clusters over the trailing seven days: the case's batch and the four before it. Other cases use their own batch. Because every novelty score is 1, the replay is a clustering-only proxy of the old system and is called that in the report.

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
def batch_sign_test(differences: Mapping[date, int], *, reps: int = 100000, seed: int = 0) -> tuple[float, int]   # one-sided p, batches with a non-zero difference
def holm(p_values: Mapping[str, float]) -> dict[str, float]  # adjusted values
def effect(a: Mapping[str, bool], b: Mapping[str, bool]) -> dict[str, float | None]   # wins, losses, absolute difference, relative improvement, odds ratio (None when losses == 0), extra positives per 100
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
- A case's pool is its announcement batch (Task 8), and the bootstrap's resampling unit is the batch. A case's rank is its place in the order of its pool (the pool includes the case). Ranks are stored, so recall at any budget is read from one run. Every run row is marked retrospective; its lists are reconstructions (see "Dates").
- `run_set` on `v1_holdout` raises `HoldoutSealedError` unless `open_holdout` is true and `systems` is all of `SYSTEMS` (a baseline that cannot run is recorded as not run, with its reason), and always when a `benchmark_runs` row for `v1_holdout` exists. The opening computes every system first, then commits all runs and results in one transaction with a manifest: the SHA-256 of the case file, of each pool's sorted ids, and the configuration hash. A failure before the commit stores nothing and leaves the seal intact. Each run stores the git commit.
- CLI: `tnl bench import|fetch|embed|run|report`. `tnl bench run --set v1_holdout` needs `--open-holdout`. `tnl bench report --set S --budget N` prints recall, intervals and the paired tests from stored ranks.

- [ ] **Step 1: Write the failing tests.**

```python
def test_recall_with_wilson_interval():
    hits, n, value, low, high = recall_at([3, 51, None, 50] + [1] * 22 + [99] * 14, 50)   # 24 of 40
    assert (hits, n) == (24, 40) and round(low, 3) == 0.446 and round(high, 3) == 0.737
def test_mcnemar_exact_values():
    assert mcnemar_one_sided(8, 0) == pytest.approx(0.0039, abs=1e-4)
    assert mcnemar_one_sided(10, 1) == pytest.approx(0.0059, abs=1e-4)
    assert mcnemar_one_sided(0, 0) == 1.0
def test_holm_orders_and_caps_at_one(): ...
def test_bootstrap_resamples_batches_not_cases(): ...        # two cases of one batch always move together
def test_sign_test_with_one_positive_per_batch_equals_mcnemar():
    assert batch_sign_test({date(2023, 1, d): 1 for d in range(1, 9)})[0] == pytest.approx(0.0039, abs=1e-4)
def test_sign_test_with_four_informative_batches_cannot_reach_0_05(): ...   # p >= 0.0625
def test_effect_of_8_wins_and_2_losses_on_30(): ...          # absolute +0.20, odds ratio 4.0, 20 extra per 100
def test_effect_with_no_loss_is_infinite_and_with_no_discordance_undefined(): ...
def test_unique_recall_counts_only_what_no_other_channel_has(): ...
def test_lead_time_is_censored_without_a_marker(): assert lead_time_days(date(2023, 1, 1), None, date(2026, 12, 1)) == (1430, True)
def test_case_missing_from_its_pool_is_a_miss(db): ...
def test_holdout_run_without_the_flag_is_refused(db): ...
def test_holdout_can_be_opened_once(db): ...                 # a second open raises and stores nothing
def test_holdout_needs_every_system(db): ...                  # a subset is refused and stores nothing
def test_failed_opening_stores_nothing_and_keeps_the_seal(db): ...
def test_development_run_can_repeat(db): ...
def test_run_records_the_configuration_hash_and_commit(db): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add benchmark metrics, the runner and the held-out seal`.

### Task 11: Collect benchmark v1 and run E1

This task produces data and a decision, not code. It collects the development cases only (2018–2022). The held-out cases are drafted later, in Task 22, after the configuration without AI is frozen here.

**Files:**
- Create: `server/bench/benchmark_v1/candidates.jsonl`, `cases.dev.jsonl`, `cases.holdout.jsonl`, `coverage.jsonl`, `disagreements.md`, `docs/research/step2-e1.md`

- [ ] **Step 1: Draft the development candidates** against `RULES.md`: every line with its evidence URLs. Controls and positives in one file.
- [ ] **Step 2: Blind labelling by another provider.** One `codex_task` of kind `research` (difficulty standard): input the shuffled first-version titles and abstracts with dates and `RULES.md`, without the draft labels; output per line `positive`, `control` or `unsure`, the category and one evidence URL it found itself. Check its file before use: one answer per line, no id missing.
- [ ] **Step 3: Write `disagreements.md`** (every line where the two labels differ, both reasons side by side) and give it to the owner. Only lines both labels agree on, or the owner settles, become cases.
- [ ] **Step 4: Fetch** (`uv run tnl bench fetch --set v1_dev`): first versions, pools, attention. Let the embedding job finish on `BENCH_DB` (`uv run tnl bench embed`).
- [ ] **Step 4a: Measure the batch rule.** For every arXiv announcement feed step 1 has stored (`server/var/arxiv-check/*.xml`, at least three), build the pool `batch_window` gives for that announcement and compare ids with the feed's new and cross-listed entries: the share of feed papers inside the pool, and the share of pool papers in the feed. Both go into `step2-e1.md`. Below 95% either way (assumption), every benchmark recall is also given for a conservative pool (the case's batch and the next one together), and the report calls the batches approximate.
- [ ] **Step 5: Check the targets.** `uv run tnl bench import` prints `targets_met`. A shortfall goes into `step2-e1.md` with its count and to the owner; the set is not padded.
- [ ] **Step 6: Run E1 on the development set only:** `uv run tnl bench run --set v1_dev --systems all --budget 50`, then `uv run tnl bench report --set v1_dev --budget 50` and `--budget 300`. Write `step2-e1.md`: recall at 50 and at 300 with intervals for C1, C2K, C2V, the four `no_ai` configurations and every baseline, overall and on the low-attention subset and per discipline; unique recall per channel; the verdicts of R1 and R2 in one line each.
- [ ] **Step 7: Apply R1, then R2**, exactly as written above, including the second run when R1 drops a channel. Change the default values of `no_ai_quotas` and `quotas` in `LabConfig` to the winner's. Any change to the C1 patterns is made now, on development results only, with a new `RULES_VERSION` (its hits are new `rule_hits` rows) and a full second run recorded beside the first.
- [ ] **Step 8: Commit** the case files, `step2-e1.md` and the configuration change, each by path.

Acceptance: the development case file imports without error; no held-out case exists yet; the batch rule's agreement is measured; `step2-e1.md` states R1 and R2 verdicts with the counts behind them.

---

## Phase C — Screening and the live lists

### Task 12: The screen engine (C3, C5)

**Files:**
- Create: `server/src/tnl/channels/screen.py`, `server/tests/channels/test_screen.py`
- Modify: `server/src/tnl/trace.py` (`record_batch` accepts `lab_day`, `cohort`, `pass_no`, `text_hashes`, `payload`), `server/src/tnl/llm/governor.py` (`Governor.call` gains `tag: str | None = None`, stored in `llm_calls.tag`), `server/src/tnl/llm/base.py` (`LLMResult` gains `call_id: int | None = None` and `cached: bool = False`; both have defaults, so no caller changes), `server/tests/llm/test_governor.py`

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
async def run_pass(db: Database, governor: Governor, backend: LLMBackend, day: date, cohort: int, phase: str, p: Pass, item_ids: Sequence[int], *,
                   config: LabConfig, seed: int, now: Callable[[], datetime], job_id: int | None,
                   should_stop: Callable[[], bool]) -> PassStats
async def model_digest(base_url: str, model: str) -> str      # from Ollama's /api/tags; raises LLMUnavailableError
```

`STRICT_SYSTEM` is `KEYED_SYSTEM` with its verdict line replaced by exactly:

```
- verdict: "yes" only if the text itself reports a measured or demonstrated result, on real hardware or real data, with a stated number or comparison, that removes such a constraint. "maybe" if it claims such an advance but the text gives no measurement. "no" otherwise. When in doubt answer "no".
```

Rules:
- `run_pass` first finishes batches of this pass and day that have members without a result, from their stored payload: the same items, order and text, even when an item has a newer version since. Then it shuffles the remaining pending ids with `seed`, cuts them into batches of `config.batch_size`, and runs the batches that hold the most C1 or C2 nominees first (the spec's order when time is short). Batch membership never depends on a nomination, so the screen's verdicts are independent of C2. For each batch it calls `record_batch` (day, cohort, pass number, each item's text hash, the exact prompt as `payload`) and one `Governor.call(purpose=p.purpose, prompt_version=f"{p.prompt_version}@{digest[:12]}", items=len(batch), scheduled=True, tag=f"{day}/{cohort}/{phase}")`, then stores the result's `call_id` on the batch. The digest in the prompt version keeps the cache from answering for another build of the model. Each batch's results are committed before the next call. If the process dies after a call and before the cache is written, that one batch is asked again; its first attempt's seconds are lost from the count.
- Answers are stored for the ids that were asked. An id not answered is asked again in a batch half the size, down to one item; an id still unanswered alone gets a trace row (`stage="screen"`, `event="unresolved"`), a `screen_unresolved` row and no result. After 3 such attempts (assumption) the item's outcome for this pass is terminal: it is not asked again, it counts as "unresolved" on the dashboard, and the pass can finish. An answered id that was not asked is counted in `strangers` and ignored. An id answered twice keeps its first answer.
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
def test_resumed_batch_sends_its_stored_prompt_even_after_a_new_version(db): ...
def test_batch_membership_is_the_same_with_and_without_nominations(db): ...   # only the order of batches differs
def test_call_is_tagged_with_day_cohort_and_phase_and_linked_to_its_batch(db): ...
def test_cache_does_not_answer_for_another_model_digest(db): ...
def test_item_unresolved_three_times_is_terminal_and_the_pass_finishes(db): ...
def test_digest_of_a_missing_model_is_unavailable(): ...           # httpx.MockTransport
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Add the screen engine: resumable passes through the governor`.

### Task 13: The lab cycle

**Files:**
- Create: `server/src/tnl/lab/cycle.py`, `server/src/tnl/lab/control.py`, `server/tests/lab/test_cycle.py`, `server/tests/lab/test_control.py`
- Modify: `server/src/tnl/runtime.py` (handler `lab.cycle`, schedule every 1,800 s when `lab_enabled`), `server/src/tnl/cli.py` (add `"tnl.lab.cycle"`), `server/tests/test_runtime.py`

**Interfaces:**
- Consumes: Tasks 5, 12, 14, 15, 16, 17 (each phase calls one function; until its task exists the phase is registered as `not_built` and skipped).
- Produces:

```python
JOB_KIND = "lab.cycle"
PHASES = ("features", "incl-1", "reader", "strict", "incl-2", "incl-3", "reader-kept", "reentry",
          "rank-base", "logit", "setwise", "rank-final", "sample")
MODEL_PHASES = ("incl-1", "reader", "strict", "incl-2", "incl-3", "reader-kept", "reentry", "logit", "setwise")
REQUIRED = {"normal": PHASES, "catchup": tuple(p for p in PHASES if p != "sample")}   # minus the phases the frozen configuration lists as not built
ROUND_ONE = ("features", "incl-1", "reader")
def due_days(s: Session, *, now: datetime, cut_hour: int, outages: Sequence[Outage]) -> list[date]   # days with items and no finished cycle, to which nothing more will arrive; oldest first
def next_work(due: Sequence[date], done_round_one: Collection[date], *, newest_share_used: float) -> tuple[date, int] | None   # the day and round to work on now
def model_seconds(s: Session, day: date, cohort: int = 0) -> float           # a cycle's cost: latency of the llm_calls tagged with it, cache hits and refusals excluded
def model_seconds_since(s: Session, since: datetime) -> float               # every lab call sent since then, for the 24-hour budget
@dataclass(frozen=True)
class Backlog: days: int; items: int; seconds_estimate: float; drain_days_estimate: float | None; warning: str | None
def backlog(s: Session, *, now: datetime, settings: Settings) -> Backlog
# lab/control.py
@dataclass(frozen=True)
class Control: paused: bool; pause_reason: str | None; paused_until: datetime | None; gpu_seconds_per_day: int; catchup_gpu_seconds_per_day: int
def get_control(s: Session, settings: Settings, *, now: datetime) -> Control     # the row's values, the settings' where the row has none
def pause(s: Session, *, reason: str, until: datetime | None, now: datetime) -> None
def resume(s: Session, *, now: datetime) -> None
def set_budgets(s: Session, *, normal: int | None, catchup: int | None, now: datetime) -> None   # 600 to 86,400 seconds each
def free_vram_mb() -> int | None                                                 # from nvidia-smi; None when it cannot be read
@dataclass
class CycleParts:
    db: Database; settings: Settings; governor: Governor; embedder: Embedder
    screen_backend: LLMBackend; reader_backend: LLMBackend; yesno: OllamaYesNo | None; config: LabConfig
async def run_cycle(parts: CycleParts, day: date, *, now: Callable[[], datetime], should_stop: Callable[[], bool]) -> str   # the state
def make_handlers(parts: CycleParts) -> dict[str, Handler]
```

Rules:
- A normal lab day is due when its window has closed. A catch-up day is due when its outage is caught up. One `lab.cycle` job works for at most 10 minutes, or until it must wait, then ends as done and queues its successor (`run_after` = now, or the time at which the budget, a pause or `lab_hours` frees work). Waiting is never a deferral, so the queue's limit of 500 deferrals is not approached.
- **Order.** The newest due day is worked first, through all its phases, so the current list is not held up by a backlog. Then the other due days, oldest first, in two rounds: round one runs `ROUND_ONE` for every backlog day, so that every waiting item is screened once and read by the second model; round two runs the remaining phases, oldest day first. While any day other than the most recently closed one is unfinished, the newest day may use at most half of the 24-hour budget; the rest is kept for the oldest days. Both shares are read from the tagged `llm_calls` of the last 24 hours, so they survive a pause or a restart. A new day adds about 37 minutes of round-one work, well under the reserved half, so round two of the oldest day always advances; neither the newest nor the oldest can be starved.
- When a frozen file exists the cycle runs with it. Before any model phase it checks that both models' digests, the interest file's version, `RULES_VERSION` and the hashes of the two prompts equal the frozen ones; a difference sets the cycle's state to `blocked` with the reason, and nothing is screened. With no frozen file it runs `default_config` and records the digests it found.
- Phases run in the order of `PHASES`; each is resumable and records `{state, items, seconds, reason}`. `incl-1` runs the batches with the most C1 and C2 nominees first (Task 12). `reader` reads the items `incl-1` rejected with the second model (purpose `audit`); above `audit_full_max` rejects it reads `audit_sample` of them, allocated by `labelling.allocate` over source × discipline × nominated-or-not with a floor of 10. `strict` is purpose `second_read` with the strict prompt. `reader-kept` reads `incl-1`'s keeps with the second model (purpose `second_read`).
- **Budget.** Before each batch of a model phase, `model_seconds_since(now - 24 h)` is compared with `lab_gpu_seconds_per_day`, or with `lab_catchup_gpu_seconds_per_day` while any day other than the most recently closed one is unfinished, down to the last overdue day. The check runs before each call; one call (about 10 seconds) can overrun it. At the budget the job defers until enough of the 24 hours has passed, and the phase's state is `waiting`. No phase is skipped or shortened for budget, volume or age. Outside `lab_hours`, model phases wait in the same way.
- **Backlog.** `backlog` counts due days and their waiting items; `seconds_estimate` = items × the median model seconds per item of the last 7 finished days (4.9 s when there are none: 2 h 20 min for 1,700 items); `drain_days_estimate` = that ÷ (the catch-up budget − a normal day's seconds), `None` when the budget leaves no spare time. Above 7 days (assumption) `warning` says so and names the setting to raise; health, `/lab` and Sources show it. Nothing is degraded automatically.
- **Pause and resume.** The owner pauses from the application (Task 20), with an optional end time. A pause takes effect before the next batch: the batch in flight finishes and is stored, then both models are unloaded so their memory is free for other programs. Every queued day, phase and batch stays as it is; resume, or the end time, continues where it stopped. A paused cycle's state is `waiting` with the reason.
- **Other GPU work.** Before a model is loaded (at the start of a phase and after any pause), `free_vram_mb()` is read; below `lab_min_free_vram_mb` the cycle waits 10 minutes and looks again, with the reason "the GPU is in use by another program". The check is skipped when the value cannot be read. This is the whole of the resource management: a manual pause, one check before loading, the optional `lab_hours` window and the two budgets. Task 21 measures what it does on this PC.
- **Durability.** Each batch's results are committed in their own transaction before the next batch starts. A batch whose call finished but whose process died before the commit is asked again by batch id and answered from the governor's cache.
- A catch-up day's cycle has kind `catchup`: every phase, lists and traces as on a normal day; no label sample; it never counts toward the 28 days.
- **Outages.** Detected outages are stored in `lab_outages`; a new outage that starts before the previous one is caught up is merged into it, and the catch-up starts again. Detection begins at the lab's first enabled cycle (`lab_control.started_at`); items first seen before it are not cycled, and their trace says so. An outage is caught up when every runnable cursor source has a run that started after it and ended complete. After 72 hours (assumption) it is closed anyway, with a `gap_note` naming the sources that did not; the note shows on `/lab` and in the report. Catch-up items form their own cohort, so a catch-up cycle for a day never touches that day's normal cycle, lists or sample.
- After the screen phases the cycle writes nominations: `C3` for an item kept in at least one inclusive pass (version `screen-incl-v1`, score = the number of passes that kept it), `C5` for an item the first pass rejected and the second reader kept.
- State at the end: `done` when every required phase of the cycle's kind is `done` (a phase is done when each of its items has a result or a terminal outcome); `partial` while a required phase could not be computed; `blocked` as above. A phase that the probe of Task 14 showed cannot be built is listed in the frozen configuration and is not required.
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
def test_pause_stops_before_the_next_batch_and_keeps_every_queued_batch(db): ...
def test_pause_unloads_both_models(db): ...
def test_resume_continues_the_same_phase_with_the_same_batches(db): ...
def test_pause_with_an_end_time_resumes_by_itself(db): ...
def test_budget_set_in_the_application_overrides_the_setting(db): ...
def test_low_free_vram_makes_the_cycle_wait_with_its_reason(db): ...
def test_unreadable_vram_does_not_block(db): ...
def test_batch_results_are_committed_before_the_next_batch_starts(db): ...
def test_simulated_14_day_outage_ends_with_every_item_through_every_phase(db): ...   # fake clock and backend: counts equal a run with no outage
def test_catch_up_cohort_does_not_touch_a_ranked_normal_day(db): ...        # the outage began mid-day: both cycles exist for that date
def test_outage_during_a_catch_up_is_merged_and_nothing_is_stranded(db): ...
def test_outage_is_closed_with_a_gap_note_after_72_hours(db): ...
def test_first_ever_start_creates_no_outage(db): ...
def test_waiting_ends_the_job_and_queues_a_successor_without_a_deferral(db): ...
def test_last_overdue_day_keeps_the_catch_up_budget(db): ...
def test_shares_of_the_budget_survive_a_restart(db): ...
def test_catch_up_day_gets_lists_but_no_sample_and_is_not_counted(db): ...
def test_killed_cycle_resumes_at_the_phase_it_was_in(db): ...       # no result stored twice
def test_done_needs_every_required_phase_of_its_kind(db): ...     # a catch-up day is done without a sample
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
- The heap, the comparisons made and the failures are stored in `rerank_runs` after every comparison, so a killed run resumes where it was and never asks a comparison twice. The returned 50 are followed by the primary order without those items.
- The `logit` arm of a day is computed only when every kept item has a score or a recorded failure; failed items rank after scored ones. The dashboard and the report give each arm's coverage (days computed, items scored, comparisons failed), and R7 compares arms only on days both were computed.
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
- Rankings are written once per day, cohort and arm, with `built_at`; a second call for an arm that exists writes nothing. So `rank-base` writes the arms that need no reranking and `rank-final` adds `logit` and `setwise` later. A list whose day has `day_basis = "published"` is a reconstruction.
- `Status` of an item, replacing step 1's fixed sentence:
  - no feature row yet: `fell_out_at="screen"`, "Not screened yet: the cycle for <day> has not run."
  - unscreenable: `fell_out_at="screen"`, "Not screened: <reason>." (role or text length), with any nominations named;
  - rejected in every pass and never nominated: `fell_out_at="screen"`, "Screened out: no in <n> of <n> screens, and no channel nominated it.";
  - nominated or kept, not in the primary 50: `fell_out_at="rank"`, "Nominated by <channels>. Place <r> in the primary list of <day>; the list holds 50." (or "below place 200");
  - in the primary 50: `shown=True`, `fell_out_at=None`, "Place <r> on <day> (<slot>)." For a catch-up day: "Place <r> in the reconstructed list for <day>, built <date> (<slot>)."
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
def test_status_names_the_place_and_the_day(db): ...          # "Place 112 in the primary list of 2026-12-20"
def test_status_of_a_shown_item(db): ...                      # shown True, "Place 14 on 2026-12-20 (C1)."
def test_status_of_an_item_in_a_reconstructed_list_names_the_build_date(db): ...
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
def sensitivity_lower_bound(rows: Sequence[Labelled], kept: Collection[int], sizes: Mapping[str, tuple[int, int]], *, alpha: float = 0.05) -> tuple[float | None, float | None]
    # one-sided lower and upper bound; sizes: stratum -> (kept items, not-kept items) over the days; exact binomial bounds per stratum, Bonferroni over the strata
def repeat_agreement(pairs: Sequence[tuple[str, str]]) -> tuple[float, float]   # raw agreement, Cohen's kappa
def stratum_table(rows: Sequence[Labelled], sizes: Mapping[str, int]) -> list[dict[str, Any]]   # per stratum: size, labels, relevant, uncertain, weight range, estimated relevant total
def operating_characteristics(sizes: Mapping[str, int], drawn: Mapping[str, int], relevant_totals: Mapping[str, float], kept_totals: Mapping[str, float], *,
                              true_values: Sequence[float] = (0.70, 0.80, 0.85, 0.90, 0.95), reps: int = 20000, seed: int = 0) -> dict[float, float]   # P(estimate >= 0.90)
def outside_interest(rows: Sequence[Labelled], interest: Collection[int], in_list: Collection[tuple[date, int]]) -> Estimate   # recall of relevant items outside the profile
```

Rules:
- Strata, exclusive, in this order of precedence: **S1** the primary list's places 1–10; **S2** its places 11–50; **S3** in the first 50 of another arm among `no_interest`, `rrf`, `no_ai`, `screen_only`, `logit`, `setwise` only; **S4** nominated by any channel or kept in any inclusive pass, in no list; **S5** rejected by every inclusive pass, kept by the second reader, not nominated; **S6** every other candidate of the day, screenable or not. The frame is every candidate (the day's technology items and its re-entries), so every item that any arm can list has a positive chance of a label. The sensitivity figure is computed over screenable items; relevant unscreenable items are reported apart.
- A sample is drawn for normal days only. A catch-up day has none: its items are dated by publication, an approximation, so it is kept out of every estimate.
- The draw: `config.sample[stratum]` items per stratum without replacement, by `random.Random(config.seed + day.toordinal())`. A stratum smaller than its draw is taken whole and its unused labels go to the next stratum of `SPILL` that has items left. No stratum with items is left with no label; if the total cannot satisfy that, the smallest draws are reduced last.
- Spill and the repeat are allocated before anything is drawn, and a weight uses the final number of fresh labels in its stratum. Over 28 days the 560 judgments are 539 fresh labels and 21 repeats. A re-entered item that already has a label is not shown again: its label is reused with the weight of the new draw.
- From shadow day `repeat_from_day` on, one S3 label becomes a blind repeat: an item sampled at least `repeat_delay_days` lab days earlier, chosen by the same generator, stored with `repeat_of` and weight 0.
- A sample row stores `stratum_size`, `stratum_drawn`, `weight = stratum_size / stratum_drawn` and a snapshot of the title, text, source name, date and URL shown.
- Estimators: a group's relevant total is the sum of weights of relevant labels in it. Sensitivity = total among `kept` ÷ total. Precision at a list = weighted relevant in the list ÷ the list's known length over the days (50 a day). Recall and sensitivity are ratios of two estimates and carry a small-sample bias, which the report states. A figure with an empty denominator is "undefined", never 0 or 1. Recall at a list = total inside ÷ total. Intervals: percentile bootstrap over lab days (10,000 resamples, seed 0); `None` when fewer than 2 days carry labels. Repeats (weight 0) enter only `repeat_agreement`.
- `operating_characteristics` repeats the 28-day draw from the observed stratum sizes, with the estimated relevant totals rescaled so that the true sensitivity takes each listed value (misses spread over the strata in the observed proportions), and returns how often the estimate reads 0.90 or more. The false-fail probability is 1 − the value at 0.90 and above; the false-pass probability is the value below 0.90. It is an estimate under the observed prevalence, and the report says so.

- [ ] **Step 1: Write the failing tests.**

```python
def test_every_screenable_item_is_in_exactly_one_stratum(): ...
def test_default_day_draws_20_with_the_planned_split(db): ...     # 2/2/2/3/5/6
def test_small_stratum_is_taken_whole_and_spills(db): ...         # S5 holds 1 item -> 1 from S5, 10 from S6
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
def test_zero_miss_bound(): assert zero_miss_bound(735 * 28, 168) == pytest.approx(364, abs=1)
def test_bootstrap_resamples_days(): ...
def test_kappa_of_perfect_agreement_is_one(): ...
def test_operating_characteristics_rise_with_the_true_value(): ...   # P(pass | 0.95) > P(pass | 0.80)
def test_lower_bound_with_no_observed_miss_is_below_one(): ...          # 168 clean reject labels of 20,580 still allow misses
def test_lower_bound_is_defined_with_no_relevant_label(): ...           # (None, None), never an exception or 1.0
def test_precision_uses_the_list_length_as_denominator(): ...
def test_unscreenable_item_in_a_baseline_list_can_be_sampled(): ...
def test_weight_uses_the_fresh_labels_after_spill_and_repeat(): ...
def test_stratum_table_lists_labels_relevant_and_weights(): ...
def test_outside_interest_counts_only_items_outside_the_profile(): ...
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

### Task 19: Missed items as benchmark cases, and one carry-over fix

**Files:**
- Create: `server/src/tnl/benchmark/missed.py`, `server/tests/benchmark/test_missed.py`
- Modify: `server/src/tnl/trace.py` (`record_missed` promotes; `why_not` coverage by partition and arXiv group), `server/tests/test_trace.py`, `server/src/tnl/api/routes_trace.py`, `web/src/features/trace/MissedForm.tsx`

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
- Missed cases are a regression list. They never enter the held-out set or any estimate as cases. Recording a miss changes no item's place in the label frame and no weight: a missed item that the day's draw selects is labelled like any other; the report shows them as "known misses" with `replay_missed`'s answer for the current configuration.
- Fix of parked finding 19: `why_not` counts a run as coverage for a GitHub repository or Stack Exchange site only when that partition was read without error in that run, and maps an arXiv id's categories to its group before judging coverage.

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
def test_recording_a_missed_item_changes_no_sample_frame_or_weight(db): ...
def test_replay_reports_the_place_under_the_current_configuration(db): ...
def test_run_that_failed_a_repository_is_not_coverage_for_it(db): ...       # finding 19
def test_arxiv_id_is_judged_against_its_own_group(db): ...                  # finding 19
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the server and web checks.** Expected: PASS.
- [ ] **Step 5: Commit** `Turn missed items into replayable cases; fix a parked step 1 finding`.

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
def shadow_days(s: Session, frozen_hash: str, frozen_at: datetime) -> list[date]   # normal days (cohort 0) whose window began at or after the freeze, state "done" under that hash, labels locked; in order
def estimates(s: Session, days: Sequence[date], *, config: LabConfig) -> dict[str, Any]     # locked days only
```
  API: `GET /api/lab/days` → the rows; `GET /api/lab/estimates` → sensitivity (both readings), precision and recall at 10 and 50 per arm, confirmed misses, repeat agreement, over locked shadow days only.
  Controls: `GET /api/lab/control` → paused, reason, end time, both budgets, free VRAM, the backlog and its estimate; `POST /api/lab/pause` (body: reason, optional `until`), `POST /api/lab/resume`, `PUT /api/lab/budgets` (body: `normal`, `catchup` in seconds). The `/lab` page shows them above the table: a pause and resume button, the two budgets as editable hours, the backlog line. `GET /api/lab/estimates` also returns `stratum_table` and, per figure, its labels and relevant labels.

- [ ] **Step 1: Write the failing tests.**

```python
def test_unique_counts_items_only_one_channel_nominated(db): ...
def test_flipped_counts_items_kept_in_some_passes_only(db): ...
def test_unscreened_backlog_names_its_oldest_day(db): ...
def test_shadow_days_skip_partial_days_and_other_configurations(db): ...
def test_shadow_days_skip_catch_up_days_pilot_days_and_unlocked_days(db): ...
def test_estimates_use_locked_days_only(db): ...              # an unlocked day's labels change nothing
def test_sources_response_carries_the_unscreened_backlog(client): ...
def test_pause_and_resume_from_the_api(client, db): ...
def test_budget_outside_10_minutes_to_24_hours_is_a_422(client): ...
def test_control_request_from_another_origin_is_refused(client): ...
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
- [ ] **Step 4a: Claims sanity check (R11).** The owner marks 30 claims drawn at random from the pilot days' first-pass results as correct, wrong or absent. The count goes into `step2-pilot.md` with R11's verdict.
- [ ] **Step 4b: The GPU on this PC.** With the owner, once each, written into `step2-pilot.md` as measured: memory held by each model while a phase runs; seconds from pressing pause until that memory is free; what happens when a cycle starts while a game, Unity or Blender is open (does the check make it wait; if it runs, items a second against the normal speed, and what the owner sees in the other program); whether `free_vram_mb()` reads a value on this PC. If the check cannot protect the owner's other work, `lab_hours` or the pause is the control, and the note says so.
- [ ] **Step 4c: A real downtime drill.** Stop the application for at least two lab days of ordinary PC use, then start it. Record: the catch-up days created and their item counts against the sources' own counts for those days; the order the days were worked in; the model seconds used per 24 hours against the catch-up budget; the time to clear against `backlog`'s estimate; that every item of every missed day has every phase. During the catch-up, end the process by force once in the middle of a batch and pause once: after each, no result is stored twice, none is missing, and the same batches continue. A fault found here is fixed before the freeze.
- [ ] **Step 5: Freeze.** `uv run tnl lab freeze` writes `server/bench/shadow_v1/config.json` (configuration, its hash, model digests, the SHA-256 of both prompts, the rule and interest versions). Commit it and `step2-pilot.md` by path. From here R8 applies.

Acceptance: three consecutive `done` days under one configuration; the frozen file committed; the downtime drill ended with every missed item through every phase and the backlog at zero; the owner has labelled a pilot day of 20 in under 25 minutes (assumption).

### Task 22: Four weeks of shadow mode

- [ ] **Step 1: Run.** 28 active lab days (normal days in state `done`) under the frozen hash, each labelled and locked by the owner. A `partial` or `blocked` day does not count, nor does a catch-up day after an outage; the run is extended by them and the clock does not restart. Labels may lag; a day is judged from the stored snapshot whenever it is labelled.
- [ ] **Step 2: Weekly check (four times), appended to `docs/research/step2-shadow-log.md`:** counted days so far; backlog zero; maximum model seconds; both digests unchanged; sources healthy (`/sources`); labels done; missed items recorded and their stages; database size. Estimates are not looked at before the last lock, except the count of confirmed misses, which opens post-mortems (R5).
- [ ] **Step 3: Post-mortem for every confirmed miss and every missed item** in `step2-shadow-log.md`: the item, the stage, the verdicts and neighbours, the cause as far as it can be told, a proposed rule or channel. Nothing in the frozen configuration changes.
- [ ] **Step 3a: Collect the held-out cases (2023–2024)**, as Task 11's steps 1 to 5 did for the development years: draft against `RULES.md`, one blind labelling task by another provider, the owner settles disagreements, fetch pools and attention (`--set v1_holdout`), check the targets. The configuration without AI is frozen; nothing is run on these cases before Task 24.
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
- [ ] **Step 5a: Personalisation (R10).** `outside_interest` for the primary arm and for `no_interest`, with the day-paired bootstrap interval of the difference; precision at 50 of both; the count of relevant labels outside the profile, and how many of them each arm listed. On the benchmark: recall at 50 of `no_ai` and of C1 alone on positives whose discipline no interest statement covers.
- [ ] **Step 5b: What the sensitivity figure can bear.** `stratum_table` and `operating_characteristics` on the 28 days, for the report's G3 block.
- [ ] **Step 6: E5 (D7).** 100 items drawn at random from the 28 primary lists. Abstract arm: the claim the first pass stored. Full-text arm, arXiv items only: one capture first (`arxiv.org/html/<id>v1`; if the page does not exist for a paper it is marked "no full text"), then the same extraction prompt over the first 12,000 characters of the full text (assumption). The owner marks each claim correct, wrong or absent in `server/var/lab/e5/claims.md`, blind to the arm. Apply R6.
- [ ] **Step 7: Exploratory, labelled as such.** `learned_ranker_cv`: regularised logistic regression on the item vector, `c1_score`, the C2 ranks and `screen_score`, cross-validated by day. One paragraph in the report; no decision rests on it.
- [ ] **Step 8: Write `step2-experiments.md`** and commit it by path.

### Task 24: Open the held-out set, write the report, gate review

**Files:**
- Create: `docs/research/step2-discovery-lab-report.md`, `docs/research/step2-decisions.md`

- [ ] **Step 1: Confirm before opening:** the `no_ai` configuration hash equals the one frozen after E1; the held-out set has no run; its case file was committed before today; a `github_token` is set or the report will say G2 is not established; D1, D4 and D5 are answered in writing.
- [ ] **Step 2: Open once:** `uv run tnl bench run --set v1_holdout --systems all --budget 50 --open-holdout`. The same opening computes the 300 budget from the stored ranks; nothing is run again.
- [ ] **Step 3: Write the report.** One table per criterion G1 to G4 with its verdict; then, each with counts and intervals: benchmark recall overall, low-attention, per discipline, per source type (arXiv only, with the coverage list beside it); every baseline with its paired test; false-positive rate on the controls; lead time with the censored share; per-channel ablation on the benchmark and on shadow data; prospective sensitivity in every reading; precision and recall at 10 and 50 per arm; top-pick recall; audit miss estimates; model seconds a day and the budget of the recommended production configuration; calls to subscription CLIs (zero); the never-seen share from Step 1; known misses and their replay; blind-repeat agreement; every "not run" and why. Known limits as the spec lists them.
  The report has two parts under separate headings, "Retrospective: the benchmark" and "Prospective: live intake", and follows the wording rules of "What the two kinds of result may be called". Each benchmark figure is given twice, for arXiv positives and for the inclusive set with the coverage list counted as misses; a discipline under 5 positives reads "unassessed". The low-attention figures name their proxies and limits, and give the strict subset and the count of positives with missing attention data. G2 carries every effect size of its definition. G3 is the block of its definition, never the estimate alone. Every list from a catch-up day or from the benchmark is called a reconstruction.
- [ ] **Step 4: Write `step2-decisions.md`:** every departure from this plan, why, and its cost if wrong.
- [ ] **Step 5: Commit both by path. Gate review with the owner** against G1 to G4. Step 3 opens only as the rule "What opens step 3" says; an undetermined or not-established result waits for the owner's decision. A fail follows "If the gate fails" above; the held-out set stays opened and is not used again for tuning.

Acceptance: every metric the spec names under "Metrics" appears in the report or is listed as not measurable with the reason; each of G1 to G4 has a verdict line computed as this plan fixed it.

---

## Order and dependencies

- Tasks 1 to 6, then 7 to 10, are code with fake inputs and can be built while Step 1's remaining measurements arrive, once the owner lets Step 2 start.
- Task 11 (benchmark collection and E1) must finish before Task 21's freeze: R2 sets quotas of the frozen configuration. The held-out cases are drafted during the shadow weeks (Task 22), after that freeze.
- Tasks 12 to 16 depend on 1 to 6; Task 13 registers later phases as they arrive (14, 15, 16, 17).
- Tasks 17 to 20 depend on 16.
- Task 21 needs the live server restarted once, with the owner. Tasks 22 to 24 are calendar time: 3 pilot days, 28 counted days, then about 3 days.
- Loss-critical tasks, to be reviewed by a second model on code and tests, not on prose: 1 (outages and lab days), 8 (pools and first versions), 10 (the seal), 12, 13, 16, 17, 18 (blindness).

## Execution (approved by the owner on 2026-12-01)

**Start.** A fresh session, once Step 1 has passed its final gate. Its first act is to check that: the *pending* sections of `docs/research/step1-intake.md` are filled, every row of `docs/research/step1-intake-corrections.md` is done, and TD-1 and TD-3 of `docs/research/tech-debt-register.md` are resolved. If any is open it stops and says which.

**Method.** `superpowers:subagent-driven-development`: a fresh subagent implements each task, a second one reviews it, the lead rules on findings. The ledger is `.superpowers/sdd/2026-12-01-step2-discovery-lab/progress.md` (git-ignored), as in step 1. The lead does Tasks 7, 11 and 21 to 24 itself, with the owner where a task says so.

**Planning is closed.** No new broad research and no new planning round. A concrete implementation problem gets one targeted check, and any departure from this plan is written into `docs/research/step2-decisions.md` with its reason and its cost if wrong. The acceptance criteria, the benchmark method, the leakage rules, the uncertainty reporting and the backlog rules are not changed by an executor.

**Models and effort** (the lead may raise a level after a failed review; it never lowers an acceptance test to pass one):

| Tasks | Implementer | Reviewer |
|---|---|---|
| Loss-critical: 1 (outages, lab days), 8, 10 (the seal, the tests), 12, 13, 16, 17 | Opus, high | A fresh Opus at high, or Codex (difficulty demanding) when the rule below allows it |
| Pure functions and channels: 2, 3, 4, 5, 6, 9, 14, 15 | Sonnet, high | Opus, medium |
| Labelling page, missed cases, dashboard: 18, 19, 20 | Sonnet, high (the web parts at medium) | Opus, medium; the lead checks each page in the browser pane; Task 18 is loss-critical for its blindness and is reviewed by a fresh Opus at high |
| Data and measurement: 7 (the rules file), 11, 21, 22, 23, 24 | The lead | The owner, at the points each task names |

**Reviews.** One review per task, on code and tests, with the task's Rules as the checklist. A fix is reviewed again only when it touched a loss path, a sampling weight, a statistical function or the held-out seal. One whole-branch review before Task 21's freeze. No review of prose.

**Codex.** Its weekly allowance stood at 78% used on 2026-12-01 (it resets on 2026-12-05). Codex is kept for what needs another provider: the two blind labelling tasks (Tasks 11 and 22) and the whole-branch review. A task review goes to Codex only when more than half of the week's allowance is left; the allowance is read before each Codex task. If Codex is at a limit when a blind labelling task is due, the task waits for the reset; it is not given to the provider that drafted the cases.

**Shared checkout.** The design session owns `spikes/`, `docs/design/` and the look of `web/src/design/`. Task 18 adds one navigation entry in `web/src/design/ui/AppShell.tsx`: look at that file's state first and add the entry without restyling anything. The live server is restarted once, in Task 21, with the owner.

**The GitHub token** (needed by Task 8's star counts and by criterion G2; set by the owner, never by a session):

1. On github.com: Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.
2. Repository access: "Public Repositories (read-only)". Permissions: add none. Expiration: 90 days or less. (A classic token with no scope ticked gives the same public read access.)
3. Put it in `server/var/config.toml` as one line, `github_token = "…"`, or in the environment variable `TNL_GITHUB_TOKEN`. `server/var/` is git-ignored. The token goes nowhere else: not into a chat, a commit, a fixture, a log or a tracked file.
4. When: after the step 1 baseline run has ended, since its configuration must not change. The value is read when `uv run tnl` starts.
5. Check: `git check-ignore -v server/var/config.toml` names the ignore rule and `git status --short` does not list the file. To withdraw it, revoke the token on GitHub and delete the line.

Not tested when this was written: that a fine-grained token with no added permission returns star timestamps. Task 8's capture step shows it; if it does not, the smallest permission that does is recorded in `step2-decisions.md`.

## After this plan

Step 3 (capabilities: the deep pass, facet extraction, the capability ledger, re-entrant triggers in production, Radar) is planned from the gate report. If the gate fails, or ends not established and the owner decides to iterate, the next plan is the iteration the report proposes, not step 3.
