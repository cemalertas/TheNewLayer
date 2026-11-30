"""The Hugging Face daily papers connector: one dated listing per day, read oldest first.

One request is ``GET /api/daily_papers?date=YYYY-MM-DD&limit=100`` and answers a JSON list of the
papers the community listed on that day. The capture of 2026-12-01 shows that ``date`` is
honoured (the dated and the undated answer list different days), so this is a dated source with
a cursor, not a snapshot. It also shows that the listing is cut at 50 papers unless ``limit``
asks for more: the connector always asks for ``PAGE_LIMIT``, and an answer that fills the limit
is a warning, because the day may be cut.

Cursor: ``{"date": <ISO date>}``, the newest day that has been read to its end. It never passes
yesterday (P4): a day is read again after it has closed, because a listing still receives papers
after its day. For the same reason a run starts ``OVERLAP_DAYS`` before the cursor and reads
every day up to and including today. A first run starts ``first_lookback_days`` (config, default
7) before today. Storing is idempotent, so the overlap costs requests only.

Resume, on every page but the run's last: ``{"date", "end"}``, the next day to read and the last
day of the window the run began with. The last page of a run carries ``resume = None`` (P2). A
resume that does not read as two dates in order, that ends in the future, that spans more than
a year or that ended more than a week ago is ignored and the run starts from the cursor (P3).

A day that fails (an error answer, an answer that is not a list) ends the run after the pages
before it, so the resume of the last stored page names that day and the next run goes on there.
``BudgetExhaustedError`` passes through unchanged (P8). A weekday before today with no papers,
and an answer that fills the limit, are warnings: the pages are kept and the run is ``partial``.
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

API_URL = "https://huggingface.co/api/daily_papers"
PAGE_LIMIT = 100  # the API's default is 50: a busy day is cut without a word
OVERLAP_DAYS = 3
DEFAULT_LOOKBACK_DAYS = 7
MAX_WINDOW_DAYS = 366
RESUME_MAX_AGE_DAYS = 7
MAX_WARNING_CHARS = 300

_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class ParsedPage:
    rows: int  # rows of the listing, converted or not
    records: list[RawRecord]
    rejected: list[Rejected]


# --- parsing --------------------------------------------------------------------------------


def _when(value: Any) -> datetime | None:
    """An ISO time with a zone as UTC; anything else is None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo is not None else None


def parse_page(payload: bytes | str) -> ParsedPage:
    """One answer of the API. Raises ``SourceError`` unless it is a JSON list (P9).

    An empty list is a valid answer (no listing on a weekend); an error object, an HTML page or
    JSON that stops half way is an error, never an empty page.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    if not isinstance(data, list):
        shown = json.dumps(data)[:MAX_WARNING_CHARS]
        raise SourceError(f"the answer is not a list of papers: {shown}")
    rows = [row if isinstance(row, Mapping) else {"row": row} for row in data]
    records, rejected = convert_rows(rows, to_record)
    return ParsedPage(rows=len(rows), records=records, rejected=rejected)


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    page = parse_page(payload)
    return page.records, page.rejected


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    paper = raw["paper"]
    if not isinstance(paper, Mapping):
        raise ValueError("paper is not an object")
    paper_id = str(paper["id"])
    arxiv_id = normalize_id("arxiv", paper_id)
    if arxiv_id is None:
        raise ValueError(f"not an arXiv id: {paper_id!r}")
    title = str(paper.get("title") or raw.get("title") or "")
    if not title.strip():
        raise ValueError("the paper has no title")
    body = str(paper.get("summary") or raw.get("summary") or "")
    # The paper's own date; the day it was listed is the fallback. Neither: a renamed field.
    published = _when(paper.get("publishedAt")) or _when(raw.get("publishedAt"))
    if published is None:
        raise ValueError(
            "no published time: paper.publishedAt is "
            f"{paper.get('publishedAt')!r} and publishedAt is {raw.get('publishedAt')!r}"
        )
    authors = tuple(
        str(a["name"])
        for a in paper.get("authors") or []
        if isinstance(a, Mapping) and a.get("name")
    )
    upvotes = paper.get("upvotes")
    observations = (
        (Obs(kind="upvotes", value_num=float(upvotes), only_on_change=True),)
        if isinstance(upvotes, int | float) and not isinstance(upvotes, bool)
        else ()
    )
    return RawRecord(
        external_id=arxiv_id,
        kind="preprint",
        url=f"https://huggingface.co/papers/{arxiv_id}",
        title=title,
        body=body,
        authors=authors,
        published_at=published,
        ids=(("arxiv", arxiv_id),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        observations=observations,
        raw=raw,
    )


# --- config, cursor and resume --------------------------------------------------------------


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


def _resume_window(resume: Mapping[str, Any] | None, today: date) -> tuple[date, date] | None:
    """The days an unfinished run goes on with; a resume that does not fit is ignored (P3)."""
    if not isinstance(resume, Mapping):
        return None
    begin, end = _day(resume.get("date")), _day(resume.get("end"))
    if begin is None or end is None or begin > end or end > today:
        return None
    if (end - begin).days > MAX_WINDOW_DAYS or (today - end).days > RESUME_MAX_AGE_DAYS:
        return None
    return begin, end


def _resume(begin: date, end: date) -> dict[str, Any]:
    return {"date": begin.isoformat(), "end": end.isoformat()}


# --- paging ---------------------------------------------------------------------------------


class HfDailyPapersConnector:
    name = "hf_daily_papers"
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
        lookback = _lookback(config)
        today = now.astimezone(UTC).date()
        yesterday = today - timedelta(days=1)
        read_to = _day(cursor.get("date")) if isinstance(cursor, Mapping) else None
        if read_to is not None:
            read_to = min(read_to, yesterday)  # a cursor from the future is not trusted

        window = _resume_window(resume, today)
        if window is not None:
            current, end = window
        else:
            current = read_to - timedelta(days=OVERLAP_DAYS) if read_to else today - lookback
            end = today

        while current <= end:
            try:
                result = await fetcher.get(
                    API_URL, params={"date": current.isoformat(), "limit": str(PAGE_LIMIT)}
                )
                parsed = parse_page(result.body)
            except SourceError as exc:
                raise SourceError(f"{current.isoformat()}: {exc}") from exc

            warnings: list[str] = []
            if parsed.rows == 0 and current < today and current.weekday() < 5:
                warnings.append(f"no papers listed for {current.isoformat()}, a weekday")
            if parsed.rows >= PAGE_LIMIT:
                warnings.append(
                    f"the listing of {current.isoformat()} holds {parsed.rows} papers, the most "
                    f"one request asks for ({PAGE_LIMIT}): the day may be cut"
                )
            # Only a closed day is read to its end, and the cursor never moves back.
            closed = min(current, yesterday)
            newest = max(read_to, closed) if read_to else closed
            etag, modified = result.validators
            yield Page(
                records=parsed.records,
                rejected=parsed.rejected,
                cursor={"date": newest.isoformat()},
                resume=None if current >= end else _resume(current + timedelta(days=1), end),
                available=parsed.rows,
                warnings=tuple(warnings),
                validators=((result.cache_key, etag, modified),) if etag or modified else (),
            )
            current += timedelta(days=1)


register(HfDailyPapersConnector())
