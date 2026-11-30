# Candidates for the matcher's test set

Task 25 of the step 1 plan (Track R). Written 2026-12-01.

SBIR was to give the matcher its retrospective test in step 4: hide an award, match the solicitation topic it was made under against capabilities built only from text older than the award, and measure recall@10. Both SBIR API endpoints answer HTTP 403, so this note asks what can replace them. It writes no product code.

## How this was checked

1. **Research by Codex** (task `codex-1796067422420-1`, gpt-6.2-sol at medium effort, 2026-11-30), with web access. Full report: `C:\Users\certa\.claude\pixel-office\runs\agy-1796067751316.json` (key `response`, local to the owner's PC). Every claim in it carries a URL. Its HEAD requests all failed inside its sandbox, so it gave no file sizes.
2. **One real request per candidate** by the lead on 2026-12-01 with `uv run tnl fetch` (User-Agent `tnl/0.1`, no key, no login): a HEAD request, or the smallest page. Results below.

Cell marks: **met** or **not met** = confirmed by a request on 2026-12-01; **met (R)** or **not met (R)** = stated by the research report with its URL and not re-checked here; **unverified** = neither.

## The criteria, fixed before looking

A candidate is usable only if it meets all six:

1. At least 500 pairs of a topic text and an award made under it, with awards from 2018 to 2024.
2. The topic text is specific (a stated technical need of at least 50 words), not an omnibus call.
3. The topic's publication date and the award's date are both given, and the topic is earlier.
4. The award has an abstract.
5. Readable by a script with no key, no login and no bot wall, or as a download the owner fetches once.
6. Nothing in its terms forbids local research use.

## Requests made on 2026-12-01

| Request | Answer |
|---|---|
| HEAD `https://data.www.sbir.gov/mod_awarddatapublic/award_data.csv` (all SBIR/STTR awards, with abstracts) | 200, `text/csv`, **395,239,764 bytes**. Over the 100 MB rule: not downloaded. |
| HEAD `https://www.sbir.gov/awards/211451` (one award page) | 200, HTML, 36,344 bytes |
| POST `https://api.reporter.nih.gov/v2/projects/search`, activity code R43, fiscal year 2022, 2 records | 200. Fields present: `opportunity_number`, `award_notice_date`, `project_start_date`, `abstract_text` (3,265 and 3,076 characters). `meta.total` = 569. **Both records name `PA-20-260`**, NIH's omnibus SBIR announcement. |
| HEAD and GET `https://grants.nih.gov/grants/guide/rfa-files/RFA-TR-24-001.html` (a targeted NIH notice) | **403** to both |
| HEAD and GET `https://www.navysbir.com/docs/NAVY_SBIR_241_v3.pdf` (a Navy topic book) | **403** to both |
| HEAD `https://science.osti.gov/-/media/sbir/pdf/funding/2024/FY24-Phase-I-Release-2-TopicsV701182024.pdf` (DOE topics) | 200, PDF, 1,480,252 bytes |
| HEAD `https://www.nasa.gov/wp-content/uploads/2024/01/sbir-24-i-v2.pdf` (NASA selections) | 200, PDF, 5,189,710 bytes |

## Candidates against the six criteria

| Candidate | 1. ≥500 pairs | 2. Specific topic | 3. Both dates, topic first | 4. Abstract | 5. Script or one download | 6. Terms |
|---|---|---|---|---|---|---|
| **SBIR.gov exports** (awards CSV and topic search export, all agencies) | unverified: no join was counted | unverified: `Description` is optional; specific for DoD, DOE, NASA topics, omnibus for NIH and NSF | unverified: `ReleaseDate` is documented; `Proposal Award Date` is the first day of performance, not the award decision | met (R): the awards export has `Abstract` | met as a one-time download of 395 MB, which needs the owner's approval; the topic export is capped at 10,000 rows (R) | met (R): no prohibition found in the SBIR and SBA policies |
| **NIH RePORTER + NIH Guide** | unverified: 569 R43 projects in FY2022 alone, but how many cite a targeted notice is unknown | **not met** for both sampled awards (omnibus `PA-20-260`); targeted notices exist, share unknown | met for the award dates; the notice's date sits on the NIH Guide page, which refuses scripts | **met** | **not met** for the topic text: the NIH Guide answers 403 to scripts; the award data itself is readable with no key | met (R) |
| **NSF awards** | not met (R): the SBIR/STTR programme does not solicit specific technologies | not met (R): broad solicitations and a routing list of topics | not met (R) | met (R) | unverified | met (R): public domain |
| **DoD topics (DSIP, Navy archive) + SBIR.gov awards** | unverified | met (R) on one sampled Navy topic | unverified | met (R) on one joined award | **not met** for scripts: the Navy topic book answers 403, DSIP answered 403 to the research; possible only as many downloads by hand | unverified |
| **DOE closed FOAs + SBIR.gov awards** | unverified | met (R) on one sampled subtopic | unverified: award decision date open | met (R) on one joined award | met for the topic PDFs (200, 1.5 MB); awards through the 395 MB SBIR.gov download | met (R): public domain |
| **NASA solicitations and selections + SBIR.gov awards** | unverified: 599 selections in 2023–24 (R) | met (R) on sampled subtopics | unverified: contract award date open | met (R) | met for the PDFs (200, 5.2 MB); awards through the SBIR.gov download | unverified: no reuse statement found for the abstract compilation |
| **NIST solicitations and awards** | not met (R): 471 awards in all years, open topics since FY2019 | met (R) on a FY2018 subtopic | unverified: fiscal year only | met (R) | met (R) | met (R) |

## Result

**No candidate meets all six criteria.** Every one has at least one criterion not met or not verified. None is called usable on plausibility.

The closest is a set joined by hand from two sources: **DOE and NASA topics (and DoD's, if the owner downloads those topic books by hand) joined to the SBIR.gov awards CSV by `Topic Code`**. Its topic texts are specific and readable, and the awards carry abstracts. Three things decide whether it reaches the bar:

1. The owner's approval to download the awards CSV once: 395 MB, over the 100 MB rule.
2. A count of the joined DOE and NASA pairs from 2018 to 2024. If it reaches 500, criterion 1 is met; this is unknown today.
3. An award date that follows the topic. SBIR.gov gives `Proposal Award Date` (first day of performance) and `Date of Notification`; whether either is filled for these agencies is unverified.

NIH is not a substitute: its sampled awards point at the omnibus announcement, whose text states no specific need, and its targeted notices refuse scripts.

## What the matcher test becomes if the count falls short

- **A smaller set**, reported with its confidence interval. With 200 pairs, recall@10 of 0.5 carries an interval of roughly ±0.07; the decision rule would have to allow for that.
- **Or topic-level matching without awards:** for each specific topic, the matcher lists the capabilities that existed before the topic's date, and the owner judges a sample by hand. This measures plausibility, not recall, and must be reported as such.

## Needed from the owner

- Whether to download the 395 MB SBIR.gov awards CSV once (step 4 needs it; nothing in step 1 or 2 does).
- Whether to fetch the DoD topic books by hand (the Navy archive and DSIP refuse scripts).
