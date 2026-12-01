"""The Hugging Face daily papers connector: one dated listing per day, read oldest first.

One request is ``GET /api/daily_papers?date=YYYY-MM-DD&limit=100&p=N`` and answers a JSON list
of the papers the community listed on that day. The capture of 2026-12-01 shows that ``date`` is
honoured (the dated and the undated answer list different days), so this is a dated source with
a cursor, not a snapshot. It also shows that an answer holds at most 50 papers unless ``limit``
asks for more (a day of 69 papers is cut without a word), and that ``p`` is a 0-based page index
(``limit=50``: ``p=0`` gave 50 papers, ``p=1`` the other 19, no overlap). Whether ``limit`` has a
maximum was not probed, so no read depends on it: each day is read with ``p = 0, 1, 2, ...``
until an answer holds no papers, and every answer is a page of its own.

Cursor: ``{"date": <ISO date>}``, the newest day that has been read to its end (to the empty
answer that follows its last papers), and ``"pending": [<ISO date>, ...]`` while some weekday
answered empty and was not read again yet (final review, finding 4). Such a day is a warning the
first time; the next run's window starts at it, however far behind the cursor it is, and the day
leaves ``pending`` when it is read to its end again (with papers, or empty a second time, which
confirms it). It never passes
yesterday (P4): a day is read again after it has closed, because a listing still receives papers
after its day. For the same reason a run starts ``OVERLAP_DAYS`` before the cursor and reads
every day up to and including today. A first run starts ``first_lookback_days`` (config, default
7) before today. Storing is idempotent, so the overlap costs requests only.

Resume, on every page but the run's last: ``{"date", "end", "p"}``, the day and the page index of
the next request and the last day of the window the run began with. The last page of a run
carries ``resume = None`` (P2). A resume that does not read as two dates in order, that ends in
the future, that spans more than a year, that ended more than a week ago or whose page index is
not a small integer is ignored and the run starts from the cursor (P3).

A day that fails (an error answer, an answer that is not a list) ends the run after the pages
before it, so the resume of the last stored page names that day and page and the next run goes
on there; the day is not in the cursor until its empty answer was read. ``BudgetExhaustedError``
passes through unchanged (P8). A weekday before today with no papers is a warning: the run is
``partial``. An answer that repeats papers already read that day (``p`` ignored) or a day of more
than ``MAX_DAY_PAGES`` pages is a ``SourceError``.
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
MAX_DAY_PAGES = 30  # 3000 papers in a day: more is an API that ignores p

_DAY = timedelta(days=1)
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


def _pending(cursor: Mapping[str, Any] | None, yesterday: date) -> set[date]:
    """The empty weekdays of the cursor that wait for a second read; unreadable ones are left out.

    A day older than a year is dropped, so that a broken entry cannot stretch every window.
    """
    listed = cursor.get("pending") if isinstance(cursor, Mapping) else None
    if not isinstance(listed, list):
        return set()
    days = {_day(value) for value in listed}
    return {
        d
        for d in days
        if d is not None and d <= yesterday and (yesterday - d).days <= MAX_WINDOW_DAYS
    }


def _resume_window(resume: Mapping[str, Any] | None, today: date) -> tuple[date, date, int] | None:
    """The day, window end and page index an unfinished run goes on with; else None (P3)."""
    if not isinstance(resume, Mapping):
        return None
    begin, end, page = _day(resume.get("date")), _day(resume.get("end")), resume.get("p")
    if begin is None or end is None or begin > end or end > today:
        return None
    if (end - begin).days > MAX_WINDOW_DAYS or (today - end).days > RESUME_MAX_AGE_DAYS:
        return None
    if isinstance(page, bool) or not isinstance(page, int) or not 0 <= page < MAX_DAY_PAGES:
        return None
    return begin, end, page


def _resume(begin: date, end: date, page: int) -> dict[str, Any]:
    return {"date": begin.isoformat(), "end": end.isoformat(), "p": page}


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
        pending = _pending(cursor, yesterday)

        window = _resume_window(resume, today)
        if window is not None:
            current, end, page = window
        else:
            current = read_to - timedelta(days=OVERLAP_DAYS) if read_to else today - lookback
            if pending:  # an empty weekday not yet confirmed is read again, however old
                current = min(current, min(pending))
            end, page = today, 0

        while current <= end:
            read: set[str] = set()  # the papers of this day that this run has read
            while True:
                try:
                    result = await fetcher.get(
                        API_URL,
                        params={
                            "date": current.isoformat(),
                            "limit": str(PAGE_LIMIT),
                            "p": str(page),
                        },
                    )
                    parsed = parse_page(result.body)
                except SourceError as exc:
                    raise SourceError(f"{current.isoformat()} p={page}: {exc}") from exc
                etag, modified = result.validators
                validators = ((result.cache_key, etag, modified),) if etag or modified else ()

                if parsed.rows == 0:
                    # The empty answer ends the day: only now is it read to its end, and the
                    # cursor never moves back or past yesterday.
                    warnings: tuple[str, ...] = ()
                    suspect = page == 0 and current < today and current.weekday() < 5
                    if suspect and current not in pending:
                        # Kept pending: the next run reads this day again, whatever the cursor.
                        warnings = (f"no papers listed for {current.isoformat()}, a weekday",)
                        pending.add(current)
                    else:
                        # Read to its end with papers, or empty a second time: confirmed.
                        pending.discard(current)
                    closed = min(current, yesterday)
                    newest = max(read_to, closed) if read_to else closed
                    following = None if current >= end else _resume(current + _DAY, end, 0)
                    whole: dict[str, Any] = {"date": newest.isoformat()}
                    if pending:
                        whole["pending"] = sorted(d.isoformat() for d in pending)
                    yield Page(
                        cursor=whole,
                        resume=following,
                        available=len(read),
                        warnings=warnings,
                        validators=validators,
                    )
                    break

                ids = {r.external_id for r in parsed.records}
                if ids and ids <= read:
                    raise SourceError(
                        f"{current.isoformat()} p={page}: the answer repeats papers already "
                        "read that day: the API ignores p"
                    )
                read |= ids
                page += 1
                if page >= MAX_DAY_PAGES:
                    raise SourceError(f"{current.isoformat()}: more than {MAX_DAY_PAGES} pages")
                yield Page(
                    records=parsed.records,
                    rejected=parsed.rejected,
                    resume=_resume(current, end, page),
                    available=len(read),
                    validators=validators,
                )
            current += _DAY
            page = 0


register(HfDailyPapersConnector())
