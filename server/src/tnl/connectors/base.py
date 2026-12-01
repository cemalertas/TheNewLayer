"""The connector contract: what every source connector provides and how it pages.

A connector turns a source's answers into :class:`~tnl.ingest.Page` objects. It never writes
to the database: ``run_source`` stores each page, with its cursor, resume and validators, in
one transaction. The paging rules P1 to P9 of the plan (Task 7) hold for every connector.
"""

from __future__ import annotations

import re
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
)
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from tnl.config import Settings
from tnl.fetch.client import Fetcher, FetchResult
from tnl.ingest import Page, RawRecord, Rejected

__all__ = [
    "CONNECTORS",
    "Connector",
    "Page",
    "RawRecord",
    "Rejected",
    "SourceError",
    "WindowAnswer",
    "convert_rows",
    "date_window_pages",
    "iso_day",
    "lookback_of",
    "raise_if_every_partition_failed",
    "register",
]

# Longer reasons are cut; the start (exception type and message) is kept.
MAX_REASON_CHARS = 2000
DEFAULT_LOOKBACK_DAYS = 7
MAX_WINDOW_DAYS = 366
RESUME_MAX_AGE_DAYS = 7
MAX_EMPTY_WINDOW_DAYS = 1  # yesterday and today: "nothing in the window" is believed for these
MAX_WINDOW_RESTARTS = 3  # passes in a row that end with a fallen total before the run fails

_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class SourceError(Exception):
    """The source answered, but not usably (a renamed field, an error document, ...)."""


def convert_rows(
    rows: Iterable[Mapping[str, Any]], to_record: Callable[[Mapping[str, Any]], RawRecord]
) -> tuple[list[RawRecord], list[Rejected]]:
    """Convert each row; a row that raises becomes a ``Rejected`` with the whole row (P9).

    The other rows of the page are kept.
    """
    records: list[RawRecord] = []
    rejected: list[Rejected] = []
    for row in rows:
        try:
            records.append(to_record(row))
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"[:MAX_REASON_CHARS]
            rejected.append(Rejected(reason=reason, raw=row))
    return records, rejected


def raise_if_every_partition_failed(attempted: Collection[str], failed: Collection[str]) -> None:
    """P8 addendum: call after yielding the warning pages of a partitioned run.

    When every partition the run attempted failed, the run is a failure, not a partial run.
    """
    tried = set(attempted)
    if tried and tried <= set(failed):
        raise SourceError(f"every partition failed: {', '.join(sorted(tried))}")


class Connector(Protocol):
    name: str
    snapshot: bool  # True: no cursor; a poll that was missed cannot be made up

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord: ...

    def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: datetime,
        settings: Settings,
    ) -> AsyncIterator[Page]: ...


CONNECTORS: dict[str, Connector] = {}


def register(connector: Connector) -> None:
    """Make ``connector`` available under its name; a second one with that name is refused."""
    existing = CONNECTORS.get(connector.name)
    if existing is not None and existing is not connector:
        raise ValueError(f"a connector named {connector.name} is registered already")
    CONNECTORS[connector.name] = connector


# --- a window of dates read by offset --------------------------------------------------------


@dataclass(frozen=True)
class WindowAnswer:
    """One answer of a source that lists the records of a window of dates by offset."""

    total: int  # the source's own count of the window (0 for a window it says is empty)
    rows: int  # records on the page, converted or not
    records: list[RawRecord]
    rejected: list[Rejected]
    empty_window: bool = False  # the source said, in its own words, that the window is empty


def lookback_of(config: Mapping[str, Any]) -> timedelta:
    """``first_lookback_days`` of the config (default 7); a bad value is a ``SourceError``."""
    days = config.get("first_lookback_days", DEFAULT_LOOKBACK_DAYS)
    if isinstance(days, bool) or not isinstance(days, int | float) or days <= 0:
        raise SourceError(f"config error: first_lookback_days must be positive, not {days!r}")
    return timedelta(days=days)


def iso_day(value: Any) -> date | None:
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
    total: int | None  # the highest total the window reported
    shrank: str | None = None  # the total fell earlier in this pass, in words
    restarts: int = 0  # how often the window was read again from offset 0 in a row


def _position(
    resume: Mapping[str, Any] | None,
    partition: Mapping[str, str],
    today: date,
) -> _Position | None:
    """Where an unfinished run goes on; a resume that does not fit is ignored (P3)."""
    if not isinstance(resume, Mapping):
        return None
    if any(resume.get(key) != value for key, value in partition.items()):
        return None
    begin, end = iso_day(resume.get("from")), iso_day(resume.get("to"))
    offset, total = resume.get("offset"), resume.get("total")
    if begin is None or end is None or begin > end or end > today:
        return None
    if (end - begin).days > MAX_WINDOW_DAYS or (today - end).days > RESUME_MAX_AGE_DAYS:
        return None
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return None
    shrank, restarts = resume.get("shrank"), resume.get("restarts", 0)
    if shrank is not None and not isinstance(shrank, str):
        return None
    if isinstance(restarts, bool) or not isinstance(restarts, int) or restarts < 0:
        return None
    if total is None:
        return _Position(begin, end, offset, None, shrank, restarts) if offset == 0 else None
    if isinstance(total, bool) or not isinstance(total, int) or total < 1 or offset >= total:
        return None
    return _Position(begin, end, offset, total, shrank, restarts)


async def date_window_pages(
    *,
    label: str,
    partition: Mapping[str, str],
    cursor: Mapping[str, Any] | None,
    resume: Mapping[str, Any] | None,
    now: datetime,
    lookback: timedelta,
    overlap: timedelta,
    get: Callable[[date, date, int], Awaitable[FetchResult]],
    parse: Callable[[bytes], WindowAnswer],
    nothing: str,
) -> AsyncIterator[Page]:
    """The pages of a source read by date: one window, by offset, to its first total.

    The window ends today and begins ``overlap`` before the cursor's day (inclusive, P6); a
    first run begins ``lookback`` before today. The cursor is ``{"date": <ISO date>}``; it is
    written on the window's last page only, and it never passes yesterday (P4): today is still
    filling, so the next run reads it again. The resume of every page but the last is the
    ``partition``, ``from``, ``to``, ``offset`` (of the next request) and ``total`` (the highest
    the window reported). One that does not fit (another partition, dates that do not read as
    two days in order, an end in the future, a window longer than a year or ended more than a
    week ago, an offset at or beyond its total) is ignored and the run starts from the cursor
    (P3).

    The window ends when the next offset reaches the total of the page just read (final review,
    finding 2): records inserted while the window is read push unread ones past the first
    page's total, so that total does not end it. A total below the highest the window reported
    ends it only when the page's own records end exactly there; a page holding records past its
    total has a wrong total and the read goes on. When the total fell during the read, a
    removed record may have shifted an unread one below the offset already passed: the window's
    last page then carries a warning, no cursor, and a resume at offset 0 without a total, so
    the next run reads the window again from its start (``run_source`` counts such a run as not
    complete). The fall is kept in the resume (``shrank``), so a stop between two pages does not
    forget it; ``restarts`` counts the passes sent back to 0 in a row, and the run fails after
    ``MAX_WINDOW_RESTARTS`` of them. An empty page where a resumed run lands (the window
    shrank below the saved offset, or a wrong answer) sends the window back to 0 as well, then
    fails the run, so the saved offset cannot fail every retry (targeted round).

    ``nothing`` is the words of the warning for a window that is empty although it spans more
    than two days: the cursor stays, so that a wrong answer cannot make the next run skip the
    days between the cursor and yesterday. An empty page under a total is a failure (P9): the
    run raises ``SourceError`` after the pages before it and the cursor stays.

    ``get`` makes one request for ``(begin, end, offset)`` and may raise ``FetchError`` (a
    ``BudgetExhaustedError`` passes through unchanged, P8); ``parse`` raises ``SourceError`` for
    an answer that is not the source's own (P9).
    """
    today = now.astimezone(UTC).date()
    yesterday = today - timedelta(days=1)
    read_to = iso_day(cursor.get("date")) if isinstance(cursor, Mapping) else None
    if read_to is not None:
        read_to = min(read_to, yesterday)  # a cursor from the future is not trusted

    where = _position(resume, partition, today)
    resumed = where is not None
    if where is None:
        begin = read_to - overlap if read_to else today - lookback
        where = _Position(begin, today, 0, None)
    begin, end, offset, first_total = where.begin, where.end, where.offset, where.total

    # The days up to the one before the window's end are closed; the end day may still fill.
    closed = min(yesterday, end - timedelta(days=1))
    whole: dict[str, Any] | None = None
    if closed >= begin:
        whole = {"date": (max(read_to, closed) if read_to else closed).isoformat()}

    window = {**partition, "from": begin.isoformat(), "to": end.isoformat()}
    most = first_total  # the highest total the window reported in this pass (or its resume)
    shrank = where.shrank  # the first fall of the total below ``most``, kept by the resume
    restarts = where.restarts

    def position(next_offset: int) -> dict[str, Any]:
        """The resume of a page that is not the window's last: the shrink and the restarts
        travel with it, so that a stop between two pages forgets neither."""
        out: dict[str, Any] = {**window, "offset": next_offset, "total": most}
        if shrank is not None:
            out["shrank"] = shrank
        if restarts:
            out["restarts"] = restarts
        return out

    def again(why: str, parsed: WindowAnswer, validators: Any) -> Page:
        """The page that sends the window back to offset 0: no cursor, a warning."""
        return Page(
            records=parsed.records,
            rejected=parsed.rejected,
            warnings=(
                f"{label} {begin}..{end}: {why}; the window is read again from offset 0 "
                "and the cursor stays",
            ),
            resume={**window, "offset": 0, "total": None, "restarts": restarts + 1},
            available=parsed.total,
            validators=validators,
        )

    landing = resumed and offset > 0  # the first request of a resumed pass, past offset 0
    while True:
        result = await get(begin, end, offset)
        try:
            parsed = parse(result.body)
        except SourceError as exc:
            raise SourceError(f"{label} {begin}..{end} at offset {offset}: {exc}") from exc
        etag, modified = result.validators
        validators = ((result.cache_key, etag, modified),) if etag or modified else ()

        if parsed.rows == 0 and landing:
            # The resume points where the window has nothing now (it shrank, or the answer is
            # wrong). Kept, the offset would fail every retry: the window is read again from 0.
            known = first_total if first_total is not None else parsed.total
            why = f"an empty page at offset {offset} of a resumed window (total {known})"
            yield again(why, parsed, validators)
            raise SourceError(f"{label} {begin}..{end}: {why}")
        landing = False
        if parsed.rows == 0:
            if parsed.empty_window and offset == 0:
                if (end - begin).days <= MAX_EMPTY_WINDOW_DAYS:
                    # Yesterday and today with nothing: the one honest empty answer.
                    yield Page(cursor=whole, available=0, validators=validators)
                else:
                    # A longer window with nothing at all is more likely a wrong answer.
                    # The cursor must not jump over the days it would skip: it stays.
                    yield Page(
                        warnings=(
                            f"{label} {begin}..{end}: {nothing} for a window of "
                            f"{(end - begin).days + 1} days; the cursor stays",
                        ),
                        available=0,
                        validators=validators,
                    )
                return
            known = first_total if first_total is not None else parsed.total
            raise SourceError(
                f"{label} {begin}..{end}: an empty page at offset {offset} "
                f"(total {known}, {'said ' + nothing if parsed.empty_window else 'no records'})"
            )
        if first_total is None:
            if parsed.total < offset + parsed.rows:
                raise SourceError(
                    f"{label} {begin}..{end}: total {parsed.total} is below the "
                    f"{parsed.rows} records of the page at offset {offset}"
                )
            first_total = parsed.total
        next_offset = offset + parsed.rows
        # A lower total that the page itself contradicts (it holds records past it) is a wrong
        # total, not a removal; one the page agrees with is a removal.
        agrees = parsed.total >= next_offset
        if most is not None and parsed.total < most and agrees and shrank is None:
            shrank = f"total {parsed.total} at offset {offset} is below {most}"
        most = parsed.total if most is None else max(most, parsed.total)
        # The window ends where this page says it ends: records inserted while the window is
        # read push unread ones past the first page's total. A total below the highest seen
        # ends it only when the page agrees with it (its last record is the total's last); a
        # page holding records past its own total has a wrong total, and the read goes on.
        last = next_offset >= parsed.total and (parsed.total >= most or next_offset == parsed.total)
        if last and shrank is not None:
            # A record removed during the read may have shifted an unread one below the offset
            # already passed: the window is read again from its start, and the cursor stays.
            # A window that keeps losing records is a failure after a few passes.
            yield again(shrank, parsed, validators)
            if restarts + 1 > MAX_WINDOW_RESTARTS:
                raise SourceError(
                    f"{label} {begin}..{end}: the window was restarted {restarts + 1} times "
                    f"in a row and its total keeps falling ({shrank})"
                )
            return
        yield Page(
            records=parsed.records,
            rejected=parsed.rejected,
            cursor=whole if last else None,
            resume=None if last else position(next_offset),
            available=parsed.total,
            validators=validators,
        )
        if last:
            return
        offset = next_offset
