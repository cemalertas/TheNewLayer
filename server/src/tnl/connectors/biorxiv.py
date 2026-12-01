"""The bioRxiv and medRxiv connector: one window of dates, read by offset until its total.

One connector, two registry rows; the config's ``server`` (``biorxiv`` or ``medrxiv``) names the
preprint server. One request is ``GET /details/{server}/{from}/{to}/{offset}`` with both dates as
``YYYY-MM-DD``: the short interval form (``7d``) is never sent, because the API has answered it
with HTTP 200 and an error text, and (on 2026-12-01) with data that has no total and no cursor.
A page holds up to 30 records; the offset of the next request is the offset of this one plus the
page's record count.

The window is the cursor's day minus ``OVERLAP`` (7 days, as NSF and NIH; inclusive, P6) to
today; a first run starts ``first_lookback_days`` (config, default 7) before today. Cursor:
``{"date": <ISO date>}``.
Resume, on every page but the last: ``{"server", "from", "to", "offset", "total"}``. Windows,
cursor, resume and the end of a window by its latest total are
:func:`tnl.connectors.base.date_window_pages`, shared with the NSF and NIH connectors. An answer
is an empty window only when it says ``"no posts found"`` at offset 0 and the window spans at
most two days; an empty page under status ``ok`` is a failure (P9). An error text with HTTP 200
is a ``SourceError``. ``BudgetExhaustedError`` passes through unchanged (P8).
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

from tnl.config import Settings
from tnl.connectors.base import (
    SourceError,
    WindowAnswer,
    convert_rows,
    date_window_pages,
    lookback_of,
    register,
)
from tnl.fetch.client import Fetcher, FetchResult
from tnl.ids import ids_from_text, normalize_id
from tnl.ingest import Obs, Page, RawRecord, Rejected

API_URL = "https://api.biorxiv.org/details"
SERVERS = ("biorxiv", "medrxiv")
MAX_WARNING_CHARS = 300
NO_POSTS = "no posts found"
OVERLAP = timedelta(days=7)

_ROW_DAY = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")  # the rows write "2026-8-17"

ParsedPage = WindowAnswer  # total: messages[0].total; empty_window: the API said "no posts found"


# --- parsing --------------------------------------------------------------------------------


def parse_page(payload: bytes | str) -> ParsedPage:
    """One answer of the API. Raises ``SourceError`` unless it is a page or an empty window (P9).

    The error text of the API with HTTP 200, a page without a total and a collection that is not
    a list are errors, never an empty page.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    messages = data.get("messages") if isinstance(data, Mapping) else None
    head = messages[0] if isinstance(messages, list) and messages else None
    if not isinstance(head, Mapping):
        raise SourceError("the answer has no messages: not a bioRxiv API answer")
    status = head.get("status")
    if not isinstance(status, str):
        raise SourceError("the answer's messages[0] has no status")
    collection = data.get("collection")
    if status.strip().lower() == NO_POSTS and not collection:
        return ParsedPage(total=0, rows=0, records=[], rejected=[], empty_window=True)
    if status != "ok":
        raise SourceError(f"the API answered: {status[:MAX_WARNING_CHARS]}")
    if not isinstance(collection, list):
        raise SourceError("the answer has no collection list")
    total = _int(head.get("total"))
    if total is None:
        raise SourceError("the answer has no messages[0].total: not a dated window")
    rows = [row if isinstance(row, Mapping) else {"row": row} for row in collection]
    records, rejected = convert_rows(rows, to_record)
    return ParsedPage(total=total, rows=len(rows), records=records, rejected=rejected)


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    page = parse_page(payload)
    return page.records, page.rejected


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _row_day(value: Any) -> datetime:
    found = _ROW_DAY.match(str(value).strip())
    if found is None:
        raise ValueError(f"date is not a day: {value!r}")
    year, month, day = (int(part) for part in found.groups())
    return datetime(year, month, day, tzinfo=UTC)


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    doi = normalize_id("doi", str(raw["doi"]))
    if doi is None:
        raise ValueError(f"not a DOI: {raw['doi']!r}")
    server = str(raw["server"]).strip().lower()
    if server not in SERVERS:
        raise ValueError(f"server is neither bioRxiv nor medRxiv: {raw['server']!r}")
    version = str(raw["version"]).strip()
    if not version:
        raise ValueError("version is empty")
    title = str(raw["title"])
    body = str(raw.get("abstract") or "")
    published_at = _row_day(raw["date"])

    links = [("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")]
    published = raw.get("published")
    if isinstance(published, str) and published.strip() not in ("", "NA"):
        journal_doi = normalize_id("doi", published)
        if journal_doi is not None:
            links.append(("published_as", "doi", journal_doi))
    category = raw.get("category")
    return RawRecord(
        external_id=doi,
        kind="preprint",
        url=f"https://www.{server}.org/content/{doi}v{version}",
        title=title,
        body=body,
        authors=tuple(a.strip() for a in str(raw.get("authors") or "").split(";") if a.strip()),
        published_at=published_at,
        ids=(("doi", doi),),
        links=tuple(links),
        observations=(
            (Obs(kind="category", value=category, only_on_change=True),)
            if isinstance(category, str) and category.strip()
            else ()
        ),
        version=f"v{version}",
        raw=raw,
    )


# --- config and paging ----------------------------------------------------------------------


def _server(config: Mapping[str, Any]) -> str:
    server = config.get("server")
    if server not in SERVERS:
        raise SourceError(f"config error: server must be one of {SERVERS}, not {server!r}")
    return str(server)


class BiorxivConnector:
    name = "biorxiv"
    snapshot = False

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        return to_record(raw)

    async def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: datetime,
        settings: Settings,
    ) -> AsyncIterator[Page]:
        server = _server(config)

        async def get(begin: date, end: date, offset: int) -> FetchResult:
            url = f"{API_URL}/{server}/{begin.isoformat()}/{end.isoformat()}/{offset}"
            return await fetcher.get(url)

        pages = date_window_pages(
            label=server,
            partition={"server": server},
            cursor=cursor,
            resume=resume,
            now=now,
            lookback=lookback_of(config),
            overlap=OVERLAP,
            get=get,
            parse=parse_page,
            nothing=NO_POSTS,
        )
        async for page in pages:
            yield page


register(BiorxivConnector())
