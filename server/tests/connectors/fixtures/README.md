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
