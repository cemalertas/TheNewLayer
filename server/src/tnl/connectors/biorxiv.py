"""The bioRxiv and medRxiv connector: one window of dates, read by offset until its total.

One connector, two registry rows; the config's ``server`` (``biorxiv`` or ``medrxiv``) names the
preprint server. One request is ``GET /details/{server}/{from}/{to}/{offset}`` with both dates as
``YYYY-MM-DD``: the short interval form (``7d``) is never sent, because the API has answered it
with HTTP 200 and an error text, and (on 2026-12-01) with data that has no total and no cursor.
A page holds up to 30 records; the offset of the next request is the offset of this one plus the
page's record count.

The window is the cursor's day (inclusive, P6) to today; a first run starts
``first_lookback_days`` (config, default 7) before today. Cursor: ``{"date": <ISO date>}``. It is
written on the window's last page only, and it never passes yesterday (P4): today is still
filling, so it is read again by the next run. Resume, on every page but the last:
``{"server", "from", "to", "offset", "total"}``, the window the run began with, the offset of the
next request and the total the window's first page reported. A resume made for the other server,
that does not read as two dates in order, that ends in the future, that spans more than a year,
that ended more than a week ago, or whose offset is not below its total, is ignored and the run
starts from the cursor (P3).

Only the total of the window's first page is trusted to end it: a later page that says another
total neither ends the window early nor extends it (the next run reads today again). An answer
with no records is an empty window only when it says ``"no posts found"`` at offset 0 and the
window spans at most two days (yesterday and today). A longer window answering that way is a
page with a warning and no cursor: the run is ``partial`` and the cursor stays, so that a wrong
answer cannot make the next run skip the days between the cursor and yesterday. An empty page
under status ``ok`` and an empty page at an offset below the total are failures (P9): the
run raises ``SourceError`` after the pages before it and the cursor stays. An error text with
HTTP 200 is a ``SourceError`` as well. ``BudgetExhaustedError`` passes through unchanged (P8).
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from tnl.config import Settings
from tnl.connectors.base import SourceError, convert_rows, register
from tnl.fetch.client import Fetcher
from tnl.ids import ids_from_text, normalize_id
from tnl.ingest import Obs, Page, RawRecord, Rejected

API_URL = "https://api.biorxiv.org/details"
SERVERS = ("biorxiv", "medrxiv")
DEFAULT_LOOKBACK_DAYS = 7
MAX_WINDOW_DAYS = 366
RESUME_MAX_AGE_DAYS = 7
MAX_WARNING_CHARS = 300
MAX_EMPTY_WINDOW_DAYS = 1  # yesterday and today: "no posts found" is believed for these
NO_POSTS = "no posts found"

_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ROW_DAY = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")  # the rows write "2026-8-17"


@dataclass(frozen=True)
class ParsedPage:
    total: int  # messages[0].total (0 for an empty window)
    rows: int  # records on the page, converted or not
    records: list[RawRecord]
    rejected: list[Rejected]
    empty_window: bool = False  # the API said "no posts found"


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


# --- config, cursor and resume --------------------------------------------------------------


def _server(config: Mapping[str, Any]) -> str:
    server = config.get("server")
    if server not in SERVERS:
        raise SourceError(f"config error: server must be one of {SERVERS}, not {server!r}")
    return str(server)


def _lookback(config: Mapping[str, Any]) -> timedelta:
    days = config.get("first_lookback_days", DEFAULT_LOOKBACK_DAYS)
    if isinstance(days, bool) or not isinstance(days, int | float) or days <= 0:
        raise SourceError(f"config error: first_lookback_days must be positive, not {days!r}")
    return timedelta(days=days)


def _day(value: Any) -> date | None:
    """An ISO date ``YYYY-MM-DD``; anything else is None."""
    if not isinstance(value, str) or not _ISO_DAY.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


@dataclass(frozen=True)
class _Position:
    begin: date
    end: date
    offset: int
    total: int | None  # the total the window's first page reported


def _position(resume: Mapping[str, Any] | None, server: str, today: date) -> _Position | None:
    """Where an unfinished run goes on; a resume that does not fit is ignored (P3)."""
    if not isinstance(resume, Mapping) or resume.get("server") != server:
        return None
    begin, end = _day(resume.get("from")), _day(resume.get("to"))
    offset, total = resume.get("offset"), resume.get("total")
    if begin is None or end is None or begin > end or end > today:
        return None
    if (end - begin).days > MAX_WINDOW_DAYS or (today - end).days > RESUME_MAX_AGE_DAYS:
        return None
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return None
    if total is None:
        return _Position(begin, end, offset, None) if offset == 0 else None
    if isinstance(total, bool) or not isinstance(total, int) or total < 1 or offset >= total:
        return None
    return _Position(begin, end, offset, total)


# --- paging ---------------------------------------------------------------------------------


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
        lookback = _lookback(config)
        today = now.astimezone(UTC).date()
        yesterday = today - timedelta(days=1)
        read_to = _day(cursor.get("date")) if isinstance(cursor, Mapping) else None
        if read_to is not None:
            read_to = min(read_to, yesterday)  # a cursor from the future is not trusted

        where = _position(resume, server, today)
        if where is None:
            where = _Position(read_to or today - lookback, today, 0, None)
        begin, end, offset, first_total = where.begin, where.end, where.offset, where.total

        # The days up to the one before the window's end are closed; the end day may still fill.
        closed = min(yesterday, end - timedelta(days=1))
        whole: dict[str, Any] | None = None
        if closed >= begin:
            whole = {"date": (max(read_to, closed) if read_to else closed).isoformat()}

        window = {"server": server, "from": begin.isoformat(), "to": end.isoformat()}
        while True:
            result = await fetcher.get(
                f"{API_URL}/{server}/{begin.isoformat()}/{end.isoformat()}/{offset}"
            )
            try:
                parsed = parse_page(result.body)
            except SourceError as exc:
                raise SourceError(f"{server} {begin}..{end} at offset {offset}: {exc}") from exc
            etag, modified = result.validators
            validators = ((result.cache_key, etag, modified),) if etag or modified else ()

            if parsed.rows == 0:
                if parsed.empty_window and offset == 0:
                    if (end - begin).days <= MAX_EMPTY_WINDOW_DAYS:
                        # Yesterday and today with no posts: the one honest empty answer.
                        yield Page(cursor=whole, available=0, validators=validators)
                    else:
                        # A longer window with no posts at all is more likely a wrong answer.
                        # The cursor must not jump over the days it would skip: it stays.
                        yield Page(
                            warnings=(
                                f"{server} {begin}..{end}: no posts found for a window of "
                                f"{(end - begin).days + 1} days; the cursor stays",
                            ),
                            available=0,
                            validators=validators,
                        )
                    return
                known = first_total if first_total is not None else parsed.total
                raise SourceError(
                    f"{server} {begin}..{end}: an empty page at offset {offset} "
                    f"(total {known}, status {'no posts found' if parsed.empty_window else 'ok'})"
                )
            if first_total is None:
                if parsed.total < offset + parsed.rows:
                    raise SourceError(
                        f"{server} {begin}..{end}: total {parsed.total} is below the "
                        f"{parsed.rows} records of the page at offset {offset}"
                    )
                first_total = parsed.total
            next_offset = offset + parsed.rows
            last = next_offset >= first_total
            yield Page(
                records=parsed.records,
                rejected=parsed.rejected,
                cursor=whole if last else None,
                resume=None if last else {**window, "offset": next_offset, "total": first_total},
                available=parsed.total,
                validators=validators,
            )
            if last:
                return
            offset = next_offset


register(BiorxivConnector())
