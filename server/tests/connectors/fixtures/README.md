# Connector fixtures

Real answers captured with `uv run tnl fetch "<url>" --out tests/connectors/fixtures/<name>`,
then trimmed by hand to at most 3 records and 30 KB with their structure kept. Tests read
these files; they never use the network.

One line per file: the file name, the URL as requested (no key, no contact address), the
capture date, and what was trimmed. When a field name in a capture differs from the plan, the
capture wins and the difference is noted here.

| File | URL | Captured | Trimmed |
|---|---|---|---|
| `arxiv_page.atom` | `https://export.arxiv.org/api/query?search_query=cat:cs.AI+OR+cat:eess.SP&sortBy=submittedDate&sortOrder=descending&start=0&max_results=3` | 2026-11-30 | Nothing: `max_results=3` gave 3 entries, 10 KB. The plan wrote `http://`; the host answers 301 to `https://`, so the connector uses `https://`. No entry carries `arxiv:doi`; none was added. |
| `arxiv_versions.atom` | `https://export.arxiv.org/api/query?id_list=1706.03762,1412.6980,2010.11929&max_results=3` | 2026-11-30 | Nothing (3 entries, 7.6 KB). Chosen for entries whose id ends in `v7`, `v9` and `v2`. |
| `arxiv_empty_page.atom` | Not a capture. Built from the head of `arxiv_page.atom` by removing every `<entry>`: `totalResults` stays 256910, `startIndex` 0, no entries. | 2026-11-30 | The real request for it, the same search with `start=900000`, was answered HTTP 500 by the host (after 3 retries); no empty page was captured. |
| `hf_daily.json` | `https://huggingface.co/api/daily_papers?date=2026-11-27` | 2026-12-01 | The 22 papers of the answer cut to the first 3; nothing else removed. Requested for Friday 27 November, not yesterday: the date differs from the undated answer either way. Field names as in the plan (`paper.id`, `paper.title`, `paper.summary`, `paper.upvotes`, `publishedAt`). The top-level `publishedAt` is the listing day minus 5 hours (2026-11-24T19:00 for the day 11-27 here) and not the paper's date; the connector takes `published_at` from `paper.publishedAt` (the paper's date) and uses the top-level one only when the paper has none. |
| `hf_daily_undated.json` | `https://huggingface.co/api/daily_papers` | 2026-12-01 | The 50 papers cut to the first 3. All list `submittedOnDailyAt` 2026-11-30, the newest day, while `hf_daily.json` lists 2026-11-27: so `date` is honoured and the source is dated, not a snapshot. |
| (not kept) | `https://huggingface.co/api/daily_papers?date=2026-11-30&limit=100` | 2026-12-01 | Third capture, not stored. The undated listing returns exactly 50 papers: that is the default limit, and yesterday's listing holds 69, so a request without `limit` silently cuts a busy day. The connector sends `limit=100`. Whether 100 is the maximum was not probed (three requests are the limit). |
| `biorxiv_page.json` | `https://api.biorxiv.org/details/biorxiv/2026-11-27/2026-11-30/0` | 2026-12-01 | The 30 records cut to the first 3; `messages` kept as captured, so it still says `count` 30 and `total` "830" (a string). Rows carry `doi`, `version`, `title`, `abstract`, `authors` (`;` separated), `date` (the rows of other captures write `2026-8-17` without zero padding), `category`, `published` (`NA` for all three) and `server` ("bioRxiv"); no row had a journal DOI in `published`. |
| `biorxiv_empty_day.json` | `https://api.biorxiv.org/details/biorxiv/2026-12-02/2026-12-02/0` | 2026-12-01 | Nothing: 67 bytes, a day with no posts yet. `{"messages":[{"status":"no posts found"}], "collection":[]}`: no `total`, no `count`, no `cursor`. |
| `biorxiv_error.json` | Not a capture. Hand-built with the wording recorded in step 0 (`docs/research/source-probes.md`, finding 3): HTTP 200 and `Both dates must be in yyyy-mm-dd format`. | 2026-12-01 | The real request, `https://api.biorxiv.org/details/biorxiv/1d`, was captured and no longer fails: it answered HTTP 200 with 256 records and `messages` of `{"status": "ok", "category": "all"}` only, no `total` and no `cursor` (the file, 599 KB, was not kept). The connector never sends the short form and refuses an answer with no total. The structure of the error answer (`messages[0].status` and an empty `collection`) is assumed from the "no posts found" answer. |
