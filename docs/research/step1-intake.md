# Step 1 — the live intake run

Started 2026-12-01 at 07:04:30 UTC on your PC (`uv run tnl` in the Terminal panel tab "tnl live run"), with every active source on its schedule. **It is not finished.** The plan asks for at least 24 hours with one stop of at least 2 hours. This page holds what was measured up to 07:10 UTC, the first runs of 30 November and 1 December, and the steps that remain.

## What remains (on your PC)

All commands run from `server/`. Times are UTC; your clock is 3 hours ahead.

1. **Run time.** Keep `uv run tnl` running until at least **2026-12-02 07:05 UTC** (10:05 your time). The stop below counts as part of the 24 hours.
2. **The stop of at least 2 hours** (once, any time before the end):
   - Note the time. In the terminal that runs the server press **Ctrl+C** once and wait for `Finished server process`. Do not close the window before that line.
   - Check: `uv run tnl queue counts` shows `leased=0` on every line.
   - Leave it stopped for 2 hours or more (the PC may sleep).
   - Start again: `uv run tnl`. Note the time.
   - After about 10 minutes check: `uv run tnl queue counts` (nothing `dead`), `uv run tnl db check` (prints nothing once the catch-up runs end), and the Sources screen at `http://127.0.0.1:8600/sources` (each source ran once after the start, with no coverage gap for cursor sources; Hacker News, a snapshot source, shows the stop as a gap, which is expected).
3. **arXiv feeds, days 2 and 3.** On 2 and 3 December after 05:30 UTC (08:30 your time), once each day, with that day's date in the file names:

```
uv run tnl fetch --out var/arxiv-check/2026-12-02-cs.xml https://rss.arxiv.org/rss/cs
uv run tnl fetch --out var/arxiv-check/2026-12-02-eess.xml https://rss.arxiv.org/rss/eess
```

4. **The comparisons**, each at least 24 hours after its feed was fetched (day 1: after 2 December 05:40 UTC; day 3: after 4 December 05:30 UTC, with the server still reading arXiv until then):

```
uv run python -I ../docs/research/step1-arxiv-check.py var/tnl.db var/arxiv-check
```

   It prints, per feed file, the ids announced, stored and absent, and writes the absent ids beside the file. An id still absent after 24 hours is a paper the intake never saw.
5. **The run's measurements**, after the 24 hours:

```
uv run python -I ../docs/research/step1-intake-measure.py var/tnl.db 2026-12-01T07:04:30+00:00
```

   Its output fills the sections marked *pending* below. Step 1 stays open until these are in.

## Sources

25 sources are active; 27 are not, each with its reason on the Sources screen.

| State | Sources and reason |
|---|---|
| Blocked (6) | DBLP and EUR-Lex: HTTP 202, a bot wall. SBIR solicitations and SBIR awards: HTTP 403. FCC equipment authorisations: HTTP 403, a bot wall. OpenReview: HTTP 403 without a token |
| Needs a key (5) | Nexar, Regulations.gov, SAM.gov, EPO OPS, USPTO ODP |
| Needs a contact address (2) | Crossref polite pool, SEC EDGAR |
| Planned (14) | Read in a later step, or a choice is needed (FDA device reports need device areas; EU funding calls' request shape is unverified) |

No source had to be newly marked blocked during the connector tasks. One repository in the GitHub list, `microsoft/onnxruntime`, answers HTTP 404, so the GitHub sources close "partial" on every run (needs your decision: fix or drop the entry). VentureBeat answers HTTP 429 to every run and is failing; since the review fixes, a 429 pauses the source and closes the host instead of failing the run.

## First runs, 30 November to 1 December

These are the connector tasks' live runs and the checks' runs. A first run looks back 7 days, so these are not daily rates.

| Source | Runs | ok / partial / failed | Pages | New items | Seen again | Versions | Rejected |
|---|---|---|---|---|---|---|---|
| arXiv | 5 | 1 / 2 / 2 | 92 | 6,701 | 73 | 29 | 0 |
| bioRxiv | 5 | 2 / 1 / 2 | 76 | 1,886 | 0 | 6 | 0 |
| medRxiv | 3 | 2 / 0 / 1 | 21 | 515 | 0 | 5 | 0 |
| Hugging Face daily papers | 3 | 2 / 0 / 1 | 18 | 159 | 167 | 27 | 0 |
| GitHub issues | 2 | 0 / 2 / 0 | 41 | 340 | 0 | 0 | 0 |
| GitHub releases | 3 | 0 / 2 / 1 | 41 | 111 | 0 | 0 | 0 |
| IETF drafts | 2 | 2 / 0 / 0 | 5 | 314 | 0 | 1 | 0 |
| NIH RePORTER | 2 | 2 / 0 / 0 | 2 | 114 | 0 | 0 | 0 |
| NSF awards | 2 | 1 / 1 / 0 | 4 | 30 | 0 | 0 | 0 |
| Federal Register | 2 | 2 / 0 / 0 | 2 | 90 | 0 | 0 | 0 |
| Stack Exchange | 2 | 2 / 0 / 0 | 16 | 39 | 0 | 0 | 0 |
| CPSC recalls | 2 | 2 / 0 / 0 | 2 | 16 | 0 | 0 | 0 |
| Hacker News | 3 | 3 / 0 / 0 | 3 | 41 | 0 | 0 | 0 |
| 12 news outlets | 1 to 3 each | all ok except VentureBeat (3 failed, HTTP 429) | 1 a run | 286 | 0 | 0 | 0 |

The failed runs: 7 were the checks' deliberate restarts (closed as `interrupted`, then resumed), 3 were VentureBeat's 429s, the rest of the partial runs were arXiv's 429s (deferred), bioRxiv's page cap on its first catch-up (resumed), the GitHub 404 above, and one NSF window that counted 22 awards and served 21 (read again by the next run). No identifier belongs to two items; no record was rejected.

### Items per day: a first measurement

Counting the stored items by their publication date over the last eight days gives **about 1,250 to 1,670 a weekday and 780 to 870 a weekend day** across the active sources (arXiv 870 to 1,150 a weekday by submission date, bioRxiv 200 to 330, medRxiv 50 to 120, the rest small). That is well below the plan's estimate of 3,000 to 6,000 a day. Two cautions: the most recent days are still filling in, as arXiv announces papers days after their submission date; and the arXiv check below found that arXiv's own cs feed announced 1,588 new and cross-listed papers on 1 December alone. The 24-hour run measures items per day by the time they were first seen, which settles it. *Pending.*

### How late items arrive

*Pending.* The first runs' shares are not meaningful: they read 7 days back by design (69 % of arXiv items were first seen more than 4 days after their date, 53 % for bioRxiv, 0 % for Hacker News and NIH).

## The restart check (spec check 2)

`uv run tnl` started at 07:03:58 UTC; arXiv's run 53 was leased by process 22148. The process was ended by force (as from Task Manager) at 07:04:16, with run 53 open after 6 pages and 36 new items and two leases held by the dead process. On the next start (07:04:30) the interrupted run closed as `failed` with the error `interrupted`, the same job was taken again by the new process (one interrupt counted) and ran to `ok` as run 55 (8 pages, 410 new items). `tnl queue counts` then showed only the new process's leases, `tnl db check` printed nothing once run 55 ended, and no identifier belonged to two items. The automated restart test passed five times in a row.

## The arXiv never-seen check

Day 1: `https://rss.arxiv.org/rss/cs` and `https://rss.arxiv.org/rss/eess` fetched at 05:38 UTC on 1 December (one request each, `tnl fetch`). The cs feed listed 2,000 entries: 1,447 new, 141 cross-listed and 412 replacements; the 1,588 new and cross-listed ids are saved in `server/var/arxiv-check/2026-12-01-cs.txt` (git-ignored). The eess feed answered HTTP 200 with an empty channel that day.

An early look, 1.5 hours after the fetch and not the plan's 24-hour comparison: 1,493 of the 1,588 ids were already stored, 95 not yet. The investigation of the same day ([step1-volume-investigation.md](step1-volume-investigation.md)) classified those 95: 46 are `math.NA` papers (the configuration lists `cs.NA`, for which arXiv's API returns nothing; `math.NA` is not configured), 49 appeared more than 5 days after their submission date and lie outside the connector's 5-day rule for good (about 3 % of that announcement), and the feed fetched on 1 December listed the announcement of 30 November, so a comparison must be keyed to the announcement a feed lists. Against arXiv's own count for 25 November the store holds 1,082 of the 1,084 papers in the configured categories. *The 24-hour comparison and days 2 and 3 are pending.* Commands for a day N (run from `server/`):

```
uv run tnl fetch --out var/arxiv-check/<date>-cs.xml https://rss.arxiv.org/rss/cs
uv run tnl fetch --out var/arxiv-check/<date>-eess.xml https://rss.arxiv.org/rss/eess
```

24 hours later, list the `new` and `cross` entries' ids that have no `item_ids` row with scheme `arxiv`; a paper the 5-day overlap lost shows up only here.

## Embedding throughput

On real intake, with the worker reading sources at the same time: 912 items embedded in 61 seconds, **67 ms an item** (15 a second), against 55 ms measured in step 0's smoke test.

## Database size

At 07:10 UTC, with 11,091 items and 7,856 vectors: database 95.1 MB plus a 4.4 MB write-ahead log; the raw source records take 14.0 MB of it. Growth per day: *pending.*

## Requests against host budgets

Every host waits 3 seconds between requests and has no hourly budget, except GitHub (1 second, 50 an hour without a token, 4,000 with one), Stack Exchange (1 second, 12 an hour), and Hacker News (1 second for Algolia, 0.2 for Firebase). A page is one request, so the pages above are the requests used, apart from retries. Without a GitHub token, reading every release listing to its end (a review fix) costs tens of pages a run for `ggml-org/llama.cpp` alone, so the GitHub runs defer and finish over hours: no item is lost, but setting `github_token` in `server/var/config.toml` avoids it. *Per-host totals for the 24-hour run: pending.*
