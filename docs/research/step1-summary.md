# Step 1 — Spine and intake: summary

Date: 2026-12-01. Branch `v2`, commits `ce883b8..` (the step-1 commits end with the commit that adds this page). This page lists what step 1 built, how it was checked, what the measurements decided, and what is still open. The plan for step 2 (Discovery Lab) is written from this page, after your review.

**Status: built and checked; the 24-hour live run is running on your PC and must finish before the gate is passed.** See [step1-intake.md](step1-intake.md).

## Outcome by task

Every task was built by a subagent, reviewed by a second one (Codex or Opus for the loss-critical ones), and fixed until its review was clean. Most tasks needed one fix round.

| Task | Result |
|---|---|
| 1–2. Settings, database layer, schema and migrations | Done. Keys only in `server/var/config.toml` or `TNL_*` variables; SQLite WAL with the version guard |
| 3–4. Work queue, events, worker, scheduler, single-instance lock | Done. Leased jobs; a killed process's jobs come back and run again |
| 5. Fetcher | Done. One request per host every 3 s (1 s for a few APIs), hourly budgets, retries, conditional requests, User-Agent `tnl/0.1`, secrets hidden from errors and logs |
| 6. Identifiers | Done. arXiv, DOI, GitHub, IETF, NSF, NIH, Hacker News, page URLs, in any pasted form |
| 7. Registry, connector contract, ingest | Done. A source keeps two positions (coverage cursor, resume); nine paging rules every connector follows |
| 8–14. Connectors | Done: arXiv, Hugging Face daily papers, bioRxiv and medRxiv, 12 news outlets (ported scrapers), GitHub issues and releases, IETF, NSF, NIH, Stack Exchange, Federal Register, CPSC, Hacker News |
| 15. Embeddings | Done. A queue job with no "embedded" flag; `bge-small-en-v1.5` on this PC |
| 16. Hybrid search | Done. The five fixed queries pass with the real model |
| 17. Trace, "Why not?", missed log, screen batches | Done. Every reason shown is built from local data |
| 18. AI governor | Done. Caps, pause on a limit, a cache; every Claude call refused until you confirm billing |
| 19–20. API, `tnl serve`, live progress over SSE | Done. `uv run tnl` starts everything; Ctrl+C stops cleanly |
| 21–23. Web app: design layer, Inbox, Trace / Why not?, Sources | Done. Provisional tokens; every value in one file, so the design pass can replace the look |
| Whole-branch review before the gate | 21 findings (2 critical). Fixed in three rounds; the rest parked with reasons in [step1-decisions.md](step1-decisions.md) |
| 24. Gate | Checks done (below); live run started 2026-12-01 07:04 UTC, *pending* |
| 25. Matcher test-set candidates (Track R) | Done: [matcher-testset-candidates.md](matcher-testset-candidates.md). No candidate meets all six criteria |
| 26. Working-screen design brief and images (Track D) | Done up to your verdict: `spikes/working-screens/` |

Checks at the last code commit (`47cebc7`): server tests 1,509 passed, 1 skipped (the optional Playwright scraper); ruff, ruff format and mypy clean. Web: 68 tests passed, type check and Biome clean, the production build works.

## Against the spec's five checks

| Check | Result | Evidence |
|---|---|---|
| 1. `uv run tnl` starts with Docker not running for this project | Passed | `docker ps` lists no container; the server answered `/api/health` |
| 2. Kill and restart mid-run | Passed | The restart test passed 5 times; by hand, a forced kill during an arXiv run left the run open and two leases held; the next start closed the run as `failed` / `interrupted`, ran the same job again to `ok`, `tnl db check` printed nothing, no identifier belonged to two items ([step1-intake.md](step1-intake.md)) |
| 3. Sources shows per-connector counts | Passed | `/api/sources` JSON saved as `server/var/sources-2026-12-01.json` (52 sources, items in total and in the last 24 hours); the Sources screen was checked in the browser |
| 4. "Why not?" returns a full trace for a known item | Passed | `https://arxiv.org/abs/2611.38020` → found, with its ids, sighting, events and status ("Not screened yet: screening starts in step 2.") |
| 5. The five fixed search queries | Passed | Ranks keyword / vector / fused: A001 1/1/1; A008 16/1/6; A018 1/1/1; A029 1/1/1; A013 1/1/1 (A021 3/3/3) |

Also: `tnl label --help` and `tnl smoke` work; the 104 ported scraper tests pass.

## Decisions the measurements forced

- **Paging follows what the APIs do, not what was assumed.** NSF's offset starts at 0; IETF refuses ordering by time; GitHub orders releases by commit date; Hugging Face caps an answer at 50 without `limit`; bioRxiv's "no posts found" is believed only for short windows. Each one changed a connector (rows 1–10 of the decisions page).
- **A listing that moves while it is read loses its tail.** The whole-branch review showed it by mock for arXiv and the shared date-window reader. arXiv now ends at the latest page's total; bioRxiv and medRxiv re-read 7 days each run, like NSF and NIH.
- **A 429 is a host-wide stop.** Every source defers and closes the host until the wait ends, instead of failing a part of its run.
- **Daily volume looks lower than planned.** About 1,250 to 1,670 items a weekday by publication date, against the plan's 3,000 to 6,000; the 24-hour run measures it properly ([step1-intake.md](step1-intake.md)).
- **Embedding keeps up.** 67 ms an item on real intake while the sources are read (55 ms in step 0).

## What step 1 did not settle

- The live run's own numbers: items per day by first sight, late arrivals, the arXiv never-seen check on three days, what happens at a stop of 2 hours or more, database growth, requests per host. All *pending* in [step1-intake.md](step1-intake.md).
- Stack Exchange questions that become visible late with an older date (migrations) are not read; how many is measured by comparing the API's own total for a closed window with the stored count.
- "Why not?" may still say "may be a miss" for a reference in a repository or site that failed in runs that also read other partitions (parked review finding 19).
- The look of the working screens waits for your verdict on the design brief.

## Needed from you

1. **Let the live run finish**: keep `uv run tnl` running to at least 2026-12-02 07:05 UTC, with one stop of 2 hours or more, then fetch the arXiv feeds on two more days ([step1-intake.md](step1-intake.md) has the steps).
2. **GitHub**: set `github_token` in `server/var/config.toml` (the GitHub sources are slow without it), and decide about `microsoft/onnxruntime`, which answers 404.
3. **VentureBeat** answers 429 to every run: keep it, or drop it.
4. **Track D**: your verdict on the six working-screen images (`spikes/working-screens/README.md`).
5. **Track R**: whether to download the 395 MB SBIR.gov awards file once, and whether to fetch the DoD topic books by hand ([matcher-testset-candidates.md](matcher-testset-candidates.md)).
6. **Review** [step1-decisions.md](step1-decisions.md): every decision taken on your behalf, with its cost if wrong.

## Inputs to the step 2 plan

- The intake volume from the 24-hour run, and the arXiv never-seen result, set the screening budget.
- The parked review findings (19, 21, 20 and the Minors) and the deferred minor findings in the execution ledger.
- Screening starts on items that already carry embeddings and traces; the governor's caps and the screen batch records (Task 17) are in place.
- The design pass replaces `web/src/design/tokens.css` and the insides of `web/src/design/ui/`, after your Track D verdict.
