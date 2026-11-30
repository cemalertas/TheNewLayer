# Step 0 — forensics of the v1 database

Read on 2026-11-30 from the old Postgres volume (`thenewlayer_postgres_data`). Only the `postgres` container was started; only `SELECT` queries were run; the container was stopped afterwards. No row was changed.

## What the database holds

| | Count |
|---|---|
| Articles | 53,244 |
| — from arXiv (bulk backfill) | 50,633 |
| — from all other sources | 2,611 |
| Sources | 156 (31 deactivated) |
| Scrape jobs | 434: 378 done, 55 failed, 1 still marked `running` |
| Trends | 13 |
| Startup ideas | 13 |

Non-arXiv articles arrived on four days only: 2,082 on 2026-07-04, 256 on 07-05, 256 on 07-06, 17 on 07-12.

## Hypotheses from the design's audit section

| Hypothesis | Verdict | Evidence |
|---|---|---|
| Many articles were never classified | **Confirmed** | 980 of 2,611 non-arXiv articles (37.5%) are unclassified. On the first day 951 of 2,082 were left behind; the 4-per-minute cap could not keep up |
| Few trends ever formed | **Confirmed** | 13 trends, all detected on one day (2026-07-05). Nothing after |
| Novelty scores were compressed into a narrow band | **Refuted, replaced** | Scores are bimodal, not compressed: 490 articles scored 1–2, 760 scored 6–8, and "8" is the most common value (390 of 1,634). Only 11 scored 10 |
| "Classified" articles can lack an embedding | **Not observed** | All 52,263 classified articles have an embedding |
| A failed scrape can leave a job stuck in `running` | **Confirmed** | 1 job is still `running` four months later |

## Findings the audit did not predict

1. **The trend ranking was an artefact of missing data.** The 50,629 backfilled arXiv papers were marked "classified" with no novelty score. The heat formula treats a missing score as 1. Twelve of the thirteen trends have a heat that is exactly log2(article count + 1): 78 articles → 6.30, 67 → 6.09, 65 → 6.04. Their rank reflects only cluster size.
2. **The top-ranked "trend" was three articles from one source** ("AI-driven Diagnostic Assistance in Clinical Care", heat 16). It outranked a 78-paper cluster because its three articles carried real LLM scores of about 8.
3. **The trends were established research areas**, not emergence: 3D Gaussian Splatting, vision-language-action models, world models, long-context LLMs. Every one was already a large, well-known topic in mid-2026.
4. **The ideas were generic**: "AI Triage Buddy", "Personal Knowledge Coach", "Warehouse Route Optimizer", "Drone Inspect AI". All 13 have zero upvotes.
5. **The busiest non-arXiv sources were aggregators and news**: Hacker News front page (126), Tom's Hardware (77), WIRED (64), The Register (59).
6. **The corpus was 96% AI/ML and CS theory**: 37,574 and 13,475 articles. Embedded Systems had 289.

## What this means for v2

- The verified root causes are structural and match the design's diagnosis: a detector that ranks by cluster size, scores that were missing for 95% of the corpus, sources that lag, and no measurement.
- One new lesson: **a missing value must never be silently replaced by a number.** In v2 a facet with no evidence is "unknown" and is shown as unknown.
- These 13 trends and 13 ideas are a usable baseline: the Discovery Lab replays this method on benchmark data and v2 has to beat it.
