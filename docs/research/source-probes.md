# Step 0 — source endpoint probes

Two runs on 2026-11-30 with `uv run tnl probe` (one request per source, User-Agent `tnl/0.1`, no keys, no retries). Raw results: `server/var/probes/`.

"ok" here means: HTTP 200, the expected content type, a non-empty body, and at least one record where a record count could be read. It does **not** mean the source is good, only that it answers a script.

## Result (second run)

| Source | Kind | Result | Records | Note |
|---|---|---|---|---|
| arxiv_api | technology | ok | 3 | |
| arxiv_oai | technology | ok | – | `Identify` call only; harvesting not exercised |
| biorxiv | technology | ok | 30 | needs a date range; see findings |
| medrxiv | technology | ok | 30 | same |
| hf_daily_papers | technology | ok | 50 | failed with a connection error in run 1 |
| gharchive | technology | ok | – | HEAD only; hourly file exists |
| github_releases | technology | ok | 3 | unauthenticated, 60 requests/hour |
| ietf_drafts | technology | ok | 3 | |
| nsf_awards | technology | ok | 3 | |
| nih_reporter | technology | ok | 3 | POST |
| nasa_t2 | technology | ok | 88 | |
| clinicaltrials | technology | ok | 3 | |
| openreview | technology | **HTTP 403** | | anonymous access refused |
| sbir_awards | technology | **HTTP 403** | | |
| fcc_eas | technology | **HTTP 403** | | refuses scripted access |
| openalex_anon | linking | ok | 3 | |
| semantic_scholar | linking | ok | 3 | HTTP 429 in run 1 (shared anonymous pool) |
| crossref_anon | linking | ok | 3 | |
| pypi_new | linking | ok | 39 | |
| crates_io | linking | ok | 3 | |
| zenodo | linking | ok | 3 | |
| openfda_510k | linking | ok | 3 | |
| dblp | linking | **HTTP 202** | | bot wall instead of data |
| hn_top | attention | ok | 500 | |
| federal_register | problem | ok | 3 | |
| stackexchange_electronics | problem | ok | 3 | |
| github_issues | problem | ok | 3 | |
| cpsc_recalls | problem | ok | 28 | |
| fda_maude | problem | ok | 3 | |
| eu_funding | problem | answers, **0 records** | 0 | request shape is a guess; not usable yet |
| sbir_solicitations | problem | **HTTP 403** | | connection error in run 1 |
| eur_lex_cra | problem | **HTTP 202** | | bot wall instead of the page |

Not called (need something from the owner first): `github_authenticated`, `openalex_keyed`, `uspto_odp`, `epo_ops`, `sam_gov`, `regulations_gov`, `grants_gov`, `nexar` need a key; `crossref_polite` and `sec_edgar` need a contact address in the request.

## Findings

1. **26 of 32 called sources answer a plain script with no key.**
2. **SBIR is blocked** (403 on both awards and solicitations; the site said "under maintenance" when the research was done). This matters more than the others: SBIR topics were the best "posted budget" problem source and SBIR awards were the planned test set for the matcher. Next action: check for bulk downloads on sbir.gov by hand; if none, the matcher test needs a different labelled set.
3. **bioRxiv's `1d` interval is not accepted**, despite the research report saying intervals like `7d` work. The API answered HTTP 200 with `"Both dates must be in yyyy-mm-dd format"`. A date range works. The first probe version called this "ok"; the probe now requires a minimum number of records, and reads them from the right field.
4. **OpenReview refuses anonymous API access** (403). It likely needs a free account token. Unverified.
5. **FCC, DBLP and EUR-Lex put scripts behind bot protection** (403 or 202 with no content). FCC needs a real scraper or a browser; DBLP has a full dump that was not probed; EUR-Lex dates can be entered by hand for the few acts watched.
6. **Hugging Face and Semantic Scholar are flaky without a key**: each failed in one run and worked in the other. Connectors for both need retry with backoff.
7. **EU funding search** answers but returned no records for the guessed request. The request format needs reading from its documentation.
8. Record counts are from a 3-item page. Nothing here measures daily volume; the 3,000–6,000 items/day estimate is still unverified.

## Step 1 connector shortlist (answers today with no key, in build order)

Technology: arXiv (API for recent, OAI-PMH for harvest) → Hugging Face daily papers → GitHub releases for vendor SDK repos → bioRxiv / medRxiv → IETF drafts → NSF awards → NIH RePORTER → GH Archive.
Problems: Stack Exchange → GitHub issues → Federal Register → CPSC recalls → FDA MAUDE.
Linking and attention: OpenAlex, Crossref, Hacker News, PyPI, crates.io.

## What the owner can unlock (all free)

- A GitHub token: raises 60 requests/hour to 5,000, which star-velocity tracking needs.
- An OpenAlex key, a SAM.gov key, an api.data.gov key (regulations.gov), a USPTO Open Data Portal key, an EPO OPS account, a Nexar account.
- A contact address for Crossref's polite pool and SEC EDGAR. These put that address in every request, so it is the owner's decision.
