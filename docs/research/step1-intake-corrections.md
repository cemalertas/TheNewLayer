# Step 1 — intake corrections after the baseline run

Decided by the owner on 2026-12-01, after [step1-volume-investigation.md](step1-volume-investigation.md). Silent loss of source coverage is an intake correctness issue and belongs to step 1; it is not deferred to the Discovery Lab. The lower daily volume is accepted as long as coverage is complete: no source or category is added to reach the unverified estimate of 3,000 to 6,000 items a day.

## What must not happen before the baseline ends

The live run that started 2026-12-01 07:04:30 UTC is the baseline. Until it has run 24 hours with its stop of 2 hours or more, and its measurements are taken ([step1-intake.md](step1-intake.md)), the active source configuration and the server's code stay as they are. Research and planning go on meanwhile.

## The corrections, in order

| # | Correction | Done when |
|---|---|---|
| 1 | Replace the invalid category `cs.NA` with `math.NA` in the arXiv group `cs_3` (`server/src/tnl/data/sources.toml`), then `uv run tnl sources sync` | For three closed days, arXiv's own count for `cat:math.NA` equals the stored count; the 46 `math.NA` papers missing from the 30 November announcement are stored |
| 2 | Papers announced more than 5 days after their submission date are never read (49 of the 1,588 new and cross-listed papers of one cs announcement: 30 new, 19 cross-listed). Choose the fix after the comparison in [step1-arxiv-late-papers.md](step1-arxiv-late-papers.md): announcement-feed reconciliation, OAI-PMH, a longer overlap, or another reliable way | For three announcements in a row, every new and cross-listed paper the announcement lists in a configured category is stored within 24 hours (0 absent), and the 49 known ones are stored |
| 3 | Explain the one unexplained paper, `2611.34204` (quant-ph): two runs of the physics group covered its date and did not store it | The cause is shown by a reproduction (the API's answer for that group and day, the run's pages, the paging position), fixed if it is a defect, and the paper is stored |
| 4 | bioRxiv, 25 November: the API counts 241 rows and the store accounts for 233 (1 new paper, 7 revision rows). The runs that read that day used the code before the 7-day overlap | After the next two bioRxiv runs the API's rows for that day are all accounted for (stored as items or versions), or each missing one is named with its cause |
| 5 | Backfill everything the gaps above lost since intake began (24 November) | The counts of rows 1 to 4 hold for every closed day from 24 November on |
| 6 | Targeted coverage tests that would have caught each gap | A test fails on the old behaviour for each: a category the API does not answer for, a paper announced late, the cause of row 3; and the per-day comparison with arXiv's own totals is repeated for 26 to 30 November, per group |

## Also in step 1's close-out

Relayed by the Step 2 planning session on 2026-12-01 as the owner's decision; both are described in [tech-debt-register.md](tech-debt-register.md) and run after the baseline, like the rows above.

| # | Item | Done when |
|---|---|---|
| 7 | TD-1 ([step1-decisions.md](step1-decisions.md) row 34): replaying an old rejected record can overwrite an item's current text | A test in which the replay of an older record leaves `latest_text` unchanged fails before the fix and passes after |
| 8 | TD-3 (row 36): a worker that cancels its own task leaves health stale. The PC is often off, so a stopped intake that looks healthy is a silent gap | Health reports the worker as down within one poll of its task ending by any path, shown by a test that fails first |

Review finding 19 (TD-2, "Why not?" and partition coverage) stays in Step 2, Task 19.

## Known from the investigation

- Against arXiv's own count for 25 November the store holds 1,082 of the 1,084 papers in the configured categories; medRxiv 55 of 55.
- The feed fetched on 1 December listed the announcement of 30 November: a comparison is keyed to the announcement a feed lists, not to the day it was fetched.
- No dead or stuck job, no stored resume, no rejected record, no cursor ahead of its records.
- The 95 ids, with category and class, are in `server/var/investigation/absent_classified.tsv` (git-ignored, on the owner's PC).
