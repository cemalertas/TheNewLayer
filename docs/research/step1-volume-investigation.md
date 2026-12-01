# Step 1: why intake volume is lower than planned, and whether anything is lost

Investigated on 2026-12-01 between 07:20 and 07:40 UTC, read-only, while the 24-hour intake run was going on. The database was opened read-only (`file:var/tnl.db?mode=ro`); no code, configuration or server state was changed. Scripts, fetched answers and the request log are in `server/var/investigation/` (git-ignored). **Measured** marks a number read from the database or from a source's answer; **Inferred** marks a conclusion drawn from those numbers.

## Short answer

- **The gap is an estimate error first, missing sources second, and loss hardly at all.** The figure of 3,000 to 6,000 items a day was never derived: no document gives it a breakdown by source, and the design labels it unverified. **Measured:** all of arXiv, every category, received 1,719 papers submitted on Wednesday 25 November; the configured categories hold 1,084 of them, and the store holds 1,082. The active sources together give about 1,470 to 1,670 distinct items for a weekday. Reaching 3,000 would need more than 1,300 items a day from sources that are not built or are blocked, and no document estimated what they would give.
- **Confirmed loss, by the connector's own rules (it will never read these):**
  - arXiv papers announced more than 5 days after their submission date, and cross-lists of older papers. In one cs announcement this was 30 new papers and 19 cross-lists, about 3 % of the 1,588 new and cross-listed papers.
  - 2611.34204: submitted 25 November in quant-ph (primary category cond-mat.str-el). It is now below the physics group's window. Why the two physics runs that covered it did not read it is unknown.
- **Silent gap in the configuration:** `cs.NA` is listed, but arXiv files those papers under `math.NA`. **Measured:** `cat:cs.NA` returns 0 papers for 25 November and `cat:math.NA` returns 30. In the cs announcement that was checked, 39 new papers and 7 cross-lists were math.NA.
- **Suspected, settled by the run at 15:57 UTC:**
  - arXiv 2611.41463 (submitted 25 November, cs.CV) is not stored, but it is inside the next run's window.
  - bioRxiv 25 November: the API counts 241 rows and the store accounts for 233. The 8 rows were not on the first page of the API's answer; the other eight pages were not fetched to save the request budget.
  - medRxiv 25 November matches exactly: 55 rows against 55.

## 1. Where the 3,000 to 6,000 estimate came from

| Where | What it says |
|---|---|
| `docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md:162` | "*Unverified until step 0:* … volume estimates (3,000–6,000 items/day)." It is the first appearance (commit f185db8). It sits under the starting source lists (`:161` technology, `:126` problems) with no arithmetic. |
| `docs/research/source-probes.md:55` | "Nothing here measures daily volume; the 3,000–6,000 items/day estimate is still unverified." The probes read 3-item pages only. |
| `docs/superpowers/plans/2026-11-30-step0-proving-ground.md:299`, `docs/research/local-model-benchmark.md:11`, `docs/superpowers/plans/2026-11-30-step1-spine-and-intake.md:1130` | The estimate is used as a working figure of 5,000 a day for screening time and vector growth. |
| `docs/superpowers/plans/2026-11-30-step1-spine-and-intake.md:1578` | Step 1 is to give "the first measurement of the '3,000 to 6,000 a day' estimate". |

No document gives an assumed volume for any single source. The archived v1 forensics (`old-system-forensics.md`) has no daily rate either. So the comparison below can only set the measured volume beside "not stated".

**Measured: stored items by publication date** (`item_sources` per source, `items.published_at`; script `volume.py`). The last two or three days are still filling in.

| Source | Assumed | 23 Nov | 24 Nov | 25 Nov | 26 Nov | 27 Nov | 28 Nov | 29 Nov | 30 Nov |
|---|---|---|---|---|---|---|---|---|---|
| arXiv | not stated | 1,059 | 1,151 | 1,084 | 866 | 923 | 487 | 598 | 369 |
| bioRxiv | not stated | 271 | 294 | 232 | 201 | 332 | 158 | 39 | 359 |
| medRxiv | not stated | 124 | 82 | 55 | 54 | 53 | 4 | 47 | 96 |
| GitHub issues | not stated | 0 | 41 | 54 | 41 | 53 | 37 | 34 | 75 |
| IETF drafts | not stated | 0 | 38 | 56 | 44 | 37 | 32 | 18 | 77 |
| HF daily papers | not stated | 69 | 51 | 57 | 28 | 23 | 3 | 0 | 0 |
| GitHub releases | not stated | 0 | 19 | 20 | 22 | 16 | 16 | 6 | 11 |
| Federal Register | not stated | 0 | 19 | 22 | 0 | 27 | 0 | 0 | 22 |
| NIH RePORTER | not stated | 0 | 0 | 0 | 0 | 0 | 114 | 0 | 0 |
| NSF, Stack Exchange, CPSC, HN, 12 outlets | not stated | 14 | 23 | 28 | 21 | 29 | 18 | 35 | 182 |
| **Rows** | | 1,537 | 1,718 | 1,608 | 1,277 | 1,493 | 869 | 777 | 1,191 |
| **Distinct items** | 3,000–6,000 | 1,473 | 1,667 | 1,552 | 1,249 | 1,470 | 866 | 777 | 1,191 |

(26 November was US Thanksgiving. arXiv's figure for 25 November is 1,084 here because two papers were first stored from Hugging Face with that date; by arXiv's own submission date the store holds 1,082.)

**Measured, the ceiling for arXiv:** `submittedDate:[202611250000 TO 202611252359]` alone gives `totalResults` 1,719 for all of arXiv. The six configured groups give 1,084 distinct papers (63 %); `cat:math.NA` adds 30.

**Sources named beside the estimate that are not active** (state from `sources`; the design does not say which of them the estimate counted):
- Blocked: OpenReview, SBIR awards, SBIR solicitations, FCC equipment filings, DBLP, EUR-Lex.
- Waiting for a key: USPTO, EPO, SAM.gov, regulations.gov, Nexar (parts).
- Waiting for a contact address: Crossref polite pool, SEC EDGAR.
- Planned, not built: GH Archive, OpenAlex, Semantic Scholar, Crossref, PyPI, crates.io, Zenodo, openFDA 510k, FDA MAUDE, EU funding, arXiv OAI-PMH.
- Planned, not in the design's lists: ClinicalTrials, NASA T2, Grants.gov.
- Chip-vendor releases are only partly covered, by `github_releases` for 15 repositories.
- Active but producing nothing: VentureBeat (HTTP 429 on every run so far).

**Inferred:**
- arXiv is the largest active source, and it cannot supply more than about 1,750 items a day even with every category.
- The 3,000 to 6,000 figure therefore assumed large contributions from patents, GH Archive, package registries, OpenReview or the linking sources, none of which is active.
- Whether linking sources were ever meant to count as items is not written down anywhere.

## 2. Completeness against each source's own count, one closed day (25 November)

### arXiv

**Query, one per group**, built as `connectors/arxiv.py:217` builds it (`cat:A OR cat:B …`), with a date range added:
`https://export.arxiv.org/api/query?search_query=(<group's cat: terms joined by OR>) AND submittedDate:[202611250000 TO 202611252359]&start=0&max_results=2000`

Each answer held all its entries; `totalResults` equalled the number of entries, and every entry's `published` fell on 25 November.

**Stored side:** arXiv items whose source record (`item_sources.raw`, the `published` field) is dated 25 November, and whose `tags` meet the group's categories.

**Papers in several groups:** a paper is counted in every group whose categories it carries, primary or cross-listed. That is what the API's `OR` query does. The distinct union is reported separately.

| Group | API `totalResults` | Stored for the group and day | API but not stored | Stored but not in API |
|---|---|---|---|---|
| cs_1 | 611 | 610 | 2611.41463 | 0 |
| cs_2 | 345 | 344 | 2611.41463 | 0 |
| cs_3 | 157 | 156 | 2611.41463 | 0 |
| cs_4 | 37 | 37 | – | 0 |
| eess | 79 | 79 | – | 0 |
| physics | 213 | 212 | 2611.34204 | 0 |
| **Distinct** | **1,084** | **1,082** | **2** | **0** |

The two papers:

- **2611.41463**
  - Submitted 2026-11-25 22:35. Categories cs.CV, cs.AI, cs.LG and cs.RO, so it belongs to cs_1, cs_2 and cs_3.
  - Its high number places it in the 1 December announcement.
  - The group cursors are now 2026-11-30 05:4x, so each of its groups reads back to 25 November 05:4x, and it is inside the 15:57 run's window.
  - **Inferred:** export.arxiv.org's search index showed the 1 December announcement in stages. At 03:58 cs_1's newest paper was 29 November 02:30, at 05:16 it was 30 November 05:44, and at 07:04 cs_4's newest was 30 November 16:55. The last cs_1 read (05:16) and the cs_3 read (about 07:04) probably came before this paper was visible.
- **2611.34204**
  - Submitted 2026-11-25 11:30. Categories cond-mat.str-el (primary) and quant-ph, so physics is its only group.
  - Two physics reads covered that date and did not store it: run 37 at 03:58 read back to 24 November 03:58, and run 55 at 07:04 read back to 24 November 02:18. It was not rejected.
  - The physics cursor is 2026-11-30 17:36, so the window now starts at 25 November 17:36. **No later run will read it: lost under the current rules.**
  - The cause is unknown. It may be a quant-ph cross-list added after announcement, or a paging fault.

### bioRxiv and medRxiv

Queries: `https://api.biorxiv.org/details/biorxiv/2026-11-25/2026-11-25/0` and the same for `medrxiv`.

The API counts rows, that is versions posted that day, and its first page names 30 of them. The store keeps one item per DOI with its latest source record. So the stored count for the day is the set of DOIs whose first stored row, or whose latest stored row, is dated 25 November.

| Server | API `total` (new papers) | Stored DOIs with a 25 Nov row (v1) | Rows on page 0 not stored |
|---|---|---|---|
| bioRxiv | 241 (170) | 233 (169) | 0 of 30 |
| medRxiv | 55 (41) | 55 (41) | 0 of 30 |

medRxiv is equal.

bioRxiv is short by 8 rows: 1 new paper and 7 revision rows. A few of those may be two versions of one DOI posted the same day, which the store keeps as one item. The other eight pages were not fetched to keep the request budget, so the missing rows are not named.

**Inferred cause:**
- The first run (30 November 23:38) read 23 to 30 November completely: 1,858 counted, 1,858 read.
- The runs of 1 December 03:57 to 03:59 still ran the old code without the 7-day overlap. Their window totals were 415 for bioRxiv and 146 for medRxiv, which only fit a window of 29 November to 1 December. The server process started 2026-12-01 07:04:29 UTC, after commit ade71cf (06:57:43 UTC) added `OVERLAP` at `connectors/biorxiv.py:46`.
- So rows dated 23 to 28 November that the API listed after 30 November 23:38 have not been read again yet. The 15:57 run reads 23 November to 1 December (`connectors/base.py:244`) and should close the gap. If it does not, the gap is a loss.

## 3. The 95 feed ids not stored at +1.5 h

**Measured, 07:22 UTC (script `absent_now.py`):** still 95 absent, 69 new and 26 cross; none was stored since the earlier check. The arXiv run before this was 07:04 to 07:05; the next is at 15:57.

**Measured:** one `id_list` request for all 95 ids returned 95 entries (`totalResults` 95). Each entry's primary category, categories, `published`, `updated` and version are in `server/var/investigation/absent_classified.tsv`.

| Class | New | Cross | What the connector's rules do |
|---|---|---|---|
| Outside configured categories | 39 | 7 | Never requested. All 46 carry `math.NA`, which arXiv's cs feed lists as cs.NA. The config names `cs.NA` (`data/sources.toml:28`), and the API matches nothing under that name (`cat:cs.NA` gives 0 papers for 25 Nov; `cat:math.NA` gives 30). |
| Inside configured categories, below every window (lost) | 30 | 19 | The group reads newest first by `submittedDate` and stops at the first page holding a paper submitted more than 5 days before its cursor (`connectors/arxiv.py:61`, `:325-327`, `:371`). These were submitted between 2026-06-29 and 2026-11-20 (new) and between 2018-03-25 and 2026-11-21 (cross), and were announced on 30 November. From the next run on, no group's window starts earlier than 25 November 05:42, so no future run reaches them. |
| Not yet reached by a run | 0 | 0 | – |

The lost ids:

- **30 new:** 2611.34946–34956, 34958, 34960, 34961, 34978, 34981, 34983–34990, 34993, 35000, 35007, 35009–35011.
- **19 cross:** 1803.09196, 1905.10797, 2603.12532, 2608.28714, 2611.06533, 2611.07487, 2611.28727, 2611.34959, 34962, 34966, 34968, 34970, 34973, 34976, 34982, 34991, 34997, 35003, 35005.

**Inferred:**
- The lowest ids of an announcement go to papers that were held back and released at once. 25 of the 30 lost new papers were submitted between 29 June and 30 October, and 23 of those 25 are cs.NI or cs.LG.
- The share of such late papers varies by day. One cs announcement gave 30 of 1,447 new papers (2 %) and 19 of 141 cross-lists (13 %).
- eess and physics announcements were not measured. The eess feed was empty.

**Measured, about the feed itself:**
- 1,377 of the feed's 1,447 new ids were first stored by run 1, at 30 November 23:03. That was before the feed's `pubDate` (1 December 00:00 −05:00).
- The new papers' submission dates run from 25 November 19:00 to 27 November 18:59.
- **Inferred:** the feed fetched at 05:38 listed the 30 November announcement, not the one of 1 December. The papers of 1 December carry ids from 2611.38151 to 2611.41706, and the store first saw them from 03:57.
- Within the feed's id range, the store holds only one cs-tagged paper that the feed lacks: 2611.35518, cond-mat.stat-mech with cs.ET. So there is no sign that the 2,000-entry total cut new papers or cross-lists. Whether it cut replacements cannot be told from the store.

## 4. Loss signals inside the database (as of 07:34 UTC; script `signals.py`)

**Runs that did not complete.**
- Every run that did not complete has a later complete run of the same source, except VentureBeat's.
- arXiv 16, 20 and 51 were completed by 37 and 55. bioRxiv 3, 19 and 23 by 4 and 38. medRxiv 17 by 21. HF 18 by 22. GitHub releases 36 by 39.
- VentureBeat: 7 runs so far, every one HTTP 429, 0 items ever. A retry is queued for 07:49. It is a snapshot source, so whatever it published meanwhile is gone by design. That is visible in its runs, not silent.

**Complete runs with a failed partition.**
- arXiv run 1 (physics group: HTTP 429) was marked complete. Physics was first read in run 37 with its own 7-day lookback, and its last page reached back to 23 November 09:30, so no physics day was skipped.
- GitHub releases and issues: `microsoft/onnxruntime` answers 404 on every run, so that repository is never read. This is a configuration fault, and it is visible.
- NSF run 9 counted 22 and served 21 and still moved the cursor to 30 November. The 7-day overlap made run 41 read 23 November to 1 December again: 30 counted, 30 read.

**Other signals.**
- **Stored resumes:** none (`sources.resume` is null for all 52 sources).
- **Rejected records:** 0.
- **Jobs:** 0 dead and 0 leased. One job is queued: VentureBeat, 3 attempts and 3 deferrals. The 27 `source.fetch` jobs that ran are done.
- **Cursors against the newest stored item:**
  - No cursor is ahead of what is stored.
  - The arXiv cursors for cs_1, cs_2 and cs_3 (30 November 05:44, 05:42 and 05:42) are about 12 hours behind the newest stored paper in those categories (17:36, which arrived through other groups' cross-lists). Being behind is the safe direction.
  - The date-window sources hold 30 November, which is never later than yesterday.
- **Coverage gaps** (rule A11, `trace.py:260`): only Hacker News. Its gaps run from 23:03 to 02:12, from 02:12 to 03:59, and from 05:15 to 07:04, each longer than 1.5 hours for an hourly snapshot source. They match the stops and restarts. Stories that entered and left the front page in those hours are lost by design; their number is unknown.
- **Cursor moved without records:** no complete run read 0 records.
- **Cursor moved past missed records:** two moves left records the run had not read. NSF run 9 is above. The bioRxiv and medRxiv runs of 03:57 to 03:59 (section 2) moved the cursor to 30 November without reading 23 to 28 November again, because they ran without the overlap.
- **`missed_items`:** one row, the deliberate Task 22 test.

**Structural channel, inferred, not measured.**
- The arXiv cursor is the newest submission date seen, and the window reaches back only 5 days from it. Any paper that becomes visible in the API more than 5 days after its submission date is never read: a late announcement, a late cross-list, or a late update of the search index.
- Section 3 measures the first two for one cs announcement. The index-lag variant shows up only as 2611.41463 so far.
- A 5-day overlap also does not cover arXiv's holiday breaks (Thanksgiving delayed this week's announcements) when the backlog is older than 5 days.

## What stays unknown until the 24-hour run ends

- **Items per day by first-seen time.** This is the real daily volume; the plan's `step1-intake-measure.py` gives it at the end of the run.
- **Whether the 15:57 runs close the open cases.**
  - Whether 2611.41463 gets stored.
  - Whether bioRxiv 25 November reaches 241 rows, the first read with the 7-day overlap. Re-run `compare_rxiv.py` against the same `net/biorxiv-2026-11-25.json` after that run; if it still differs, fetching the other eight pages names the missing rows.
- **Whether the staged search index loses papers.** Repeat section 2 for 26 to 30 November once those days have closed, at one request per group. A paper in the API but not stored, with a submission date older than its group's cursor minus 5 days, is lost.
- **Days 2 and 3 of the announcement-feed check.** Compare each feed with the store keyed to the announcement it lists, not to the time it was fetched, since the 05:38 feed listed the previous announcement. The eess feed of 1 December was empty, so eess has no check yet.
- **How large the late-announcement loss is outside cs, and on an ordinary week.**

## Requests used

12 of 12, all HTTP 200, no 429, at least 11 seconds apart, through `uv run tnl fetch --out <file> "<url>"`. The log is `server/var/investigation/fetch_log.txt`.
- export.arxiv.org, 10 requests: 1 `id_list` for 95 ids, 6 group-and-day queries, and 3 `totalResults` checks (all of arXiv, `cat:math.NA` and `cat:cs.NA` for 25 November).
- api.biorxiv.org, 2 requests: page 0 for bioRxiv and page 0 for medRxiv for 25 November.
