"""The IETF drafts connector: an open window of modification times, read by offset in ``id`` order.

One request is ``GET https://datatracker.ietf.org/api/v1/doc/document/?type=draft&
time__gte=<ISO time>&order_by=id&limit=100&offset=N&format=json``. The plan paged by key, oldest
first (``order_by=time``), but the datatracker answers that with HTTP 400 (checked twice on
2026-12-01); ``order_by=id`` is accepted and gives a stable order, and ``time__gte`` is honoured.
The window starts one hour before the cursor's time (a first run starts ``first_lookback_days``
before now, config, default 7) and has no end bound.

Why reading by offset in ``id`` order cannot skip a draft: ``time`` only grows, so a draft in the
window stays in it, and it keeps its ``id`` position. A draft that enters the window (modified
since) can sit before the offset of the read and push every later draft down by one: one is
read twice, and the last draft moves one place past where the run expected the list to end. So
a full page never ends the run, even when its offset reaches the first page's total: the next
offset is asked for. The run ends at a page with fewer rows than the page size (the server's
own ``meta.limit``, else 100) whose end is at or past the first total, or at an empty page at or
past it. A new draft has a larger ``id``: it is appended, and read if the run is still going.
Whatever was modified after the run started is read again by the next run, because the cursor
is the time of the run's first request.

Cursor, on the run's last page only: ``{"time": <ISO time of the run's first request>}``; it
never moves back and a cursor from the future is not trusted. Resume, on every other page:
``{"since", "offset", "total", "started"}``: the window start and the run's start the run began
with, the offset of the next request and the total (``meta.total_count``) of the first page. A
resume that does not fit (times that do not read as two times in order, a start in the future or
more than a week old, an offset more than a page past its total) is ignored and the run starts
from the cursor (P3).

An empty page under the first total is a failure (P9), and so is a page whose total is lower than
the first one (rows never leave the window): its drafts are yielded first, without a cursor and
without a resume, and the run then raises ``SourceError``. An empty page under a lower total
cannot be read past: it is yielded as a page with no records and no resume. Either way the retry
reads the window again from the unchanged cursor, never from an offset of a pass whose total
fell (final review and re-review, finding 5).

An empty first answer (``total_count`` 0) is never believed: the datatracker says nothing in
words, an honest empty window and a wrong answer look the same, and about forty drafts change on
a normal day. It is a page with a warning and no cursor, so the
run is ``partial`` and the next window is longer. A missing ``meta`` or ``objects`` and an error
document are ``SourceError`` as well. ``BudgetExhaustedError`` passes through unchanged (P8).

``version`` is ``rev``: a new revision of a draft is a new version of the same item, found by
the draft's ``name`` (which carries no revision) and by the id ``("ietf", <name>)``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from tnl.config import Settings
from tnl.connectors.base import SourceError, WindowAnswer, convert_rows, lookback_of, register
from tnl.fetch.client import Fetcher
from tnl.ids import ids_from_text, normalize_id
from tnl.ingest import Page, RawRecord, Rejected

API_URL = "https://datatracker.ietf.org/api/v1/doc/document/"
DOC_URL = "https://datatracker.ietf.org/doc/"
PAGE_SIZE = 100
MARGIN = timedelta(hours=1)  # the window starts this long before the cursor's time
RESUME_MAX_AGE = timedelta(days=7)
MAX_WARNING_CHARS = 300


# --- parsing --------------------------------------------------------------------------------


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _when(value: Any) -> datetime | None:
    """An ISO time as UTC (one without a zone is read as UTC); anything else is None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


@dataclass(frozen=True)
class IetfAnswer(WindowAnswer):
    limit: int | None = None  # meta.limit: the page size the server applied


def parse_page(payload: bytes | str) -> IetfAnswer:
    """One answer of the API. Raises ``SourceError`` unless it is a page or an empty window (P9).

    An answer without ``meta.total_count``, an ``objects`` that is not a list and an error
    document with HTTP 200 are errors, never an empty page.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    meta = data.get("meta") if isinstance(data, Mapping) else None
    if not isinstance(meta, Mapping):
        said = data.get("error") or data.get("message") if isinstance(data, Mapping) else None
        if isinstance(said, str) and said.strip():
            raise SourceError(f"the API answered: {' '.join(said.split())[:MAX_WARNING_CHARS]}")
        raise SourceError("the answer has no meta: not a datatracker answer")
    total = _int(meta.get("total_count"))
    if total is None or total < 0:
        raise SourceError("the answer has no meta.total_count: not a datatracker answer")
    objects = data.get("objects")
    if not isinstance(objects, list):
        raise SourceError("the answer has no objects list")
    rows = [row if isinstance(row, Mapping) else {"row": row} for row in objects]
    records, rejected = convert_rows(rows, to_record)
    limit = _int(meta.get("limit"))
    return IetfAnswer(
        total=total,
        rows=len(rows),
        records=records,
        rejected=rejected,
        empty_window=not rows and total == 0,
        limit=limit if limit is not None and limit > 0 else None,
    )


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    page = parse_page(payload)
    return page.records, page.rejected


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    name = str(raw["name"]).strip()
    ietf_id = normalize_id("ietf", name)
    if not name.startswith("draft-") or ietf_id is None:
        raise ValueError(f"name is not a draft name: {raw['name']!r}")
    rev = str(raw["rev"]).strip()
    if not rev:
        raise ValueError("rev is empty")
    title = str(raw["title"])
    if not title.strip():
        raise ValueError("title is empty")
    body = str(raw.get("abstract") or "")
    published_at = _when(raw["time"])
    if published_at is None:
        raise ValueError(f"time is not a time: {raw['time']!r}")
    return RawRecord(
        external_id=name,
        kind="draft",
        url=f"{DOC_URL}{name}/",
        title=title,
        body=body,
        published_at=published_at,
        ids=(("ietf", ietf_id),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        version=rev,
        raw=raw,
    )


# --- resume ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Position:
    since: datetime
    started: datetime
    offset: int
    total: int


def _position(resume: Mapping[str, Any] | None, now: datetime) -> _Position | None:
    """Where an unfinished run goes on; a resume that does not fit is ignored (P3)."""
    if not isinstance(resume, Mapping):
        return None
    since, started = _when(resume.get("since")), _when(resume.get("started"))
    offset, total = resume.get("offset"), resume.get("total")
    if since is None or started is None or since > started or started > now:
        return None
    if now - started > RESUME_MAX_AGE:
        return None
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return None
    if isinstance(total, bool) or not isinstance(total, int) or total < 1:
        return None
    if offset > total + PAGE_SIZE:  # a run that went on past its total by more than a page
        return None
    return _Position(since, started, offset, total)


# --- paging ---------------------------------------------------------------------------------


class IetfConnector:
    name = "ietf_drafts"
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
        lookback = lookback_of(config)
        now = now.astimezone(UTC)
        read_to = _when(cursor.get("time")) if isinstance(cursor, Mapping) else None
        if read_to is not None:
            read_to = min(read_to, now)  # a cursor from the future is not trusted

        where = _position(resume, now)
        if where is not None:
            since, started, offset, first_total = (
                where.since,
                where.started,
                where.offset,
                where.total,
            )
        else:
            since = read_to - MARGIN if read_to else now - lookback
            started, offset, first_total = now, 0, None
        # The cursor never moves back.
        done = {"time": (max(started, read_to) if read_to else started).isoformat()}
        window = {"since": since.isoformat(), "started": started.isoformat()}

        while True:
            result = await fetcher.get(
                API_URL,
                params={
                    "type": "draft",
                    "time__gte": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "order_by": "id",
                    "limit": str(PAGE_SIZE),
                    "offset": str(offset),
                    "format": "json",
                },
            )
            try:
                parsed = parse_page(result.body)
            except SourceError as exc:
                raise SourceError(f"ietf drafts since {since} at offset {offset}: {exc}") from exc
            etag, modified = result.validators
            validators = ((result.cache_key, etag, modified),) if etag or modified else ()

            if parsed.rows == 0:
                if first_total is None:
                    if parsed.empty_window:
                        # The answer is the same for an honest empty window and a wrong one,
                        # and a normal day changes dozens of drafts: never believed, the
                        # cursor stays and the next window is longer.
                        yield Page(
                            warnings=(
                                f"ietf drafts since {since}: the answer holds no draft; "
                                "the cursor stays",
                            ),
                            available=0,
                            validators=validators,
                        )
                        return
                    raise SourceError(
                        f"ietf drafts since {since}: an empty page at offset {offset} "
                        f"(total {parsed.total})"
                    )
                if parsed.total < first_total:
                    # Nothing more can be read under the obsolete total: a page without records
                    # clears the resume (the records read before stay stored), so the retry
                    # starts again from the unchanged cursor instead of failing here for good.
                    yield Page(available=parsed.total, validators=validators)
                    raise SourceError(_lower_total(since, offset, parsed.total, first_total))
                if offset >= first_total:
                    # Read to the end of the list: the page after a full last page is empty.
                    yield Page(cursor=done, available=parsed.total, validators=validators)
                    return
                raise SourceError(
                    f"ietf drafts since {since}: an empty page at offset {offset} "
                    f"(total {first_total})"
                )
            anomaly: str | None = None
            if first_total is None:
                if parsed.total < offset + parsed.rows:
                    raise SourceError(
                        f"ietf drafts since {since}: total {parsed.total} is below the "
                        f"{parsed.rows} drafts of the page at offset {offset}"
                    )
                first_total = parsed.total
            elif parsed.total < first_total:
                anomaly = _lower_total(since, offset, parsed.total, first_total)
            next_offset = offset + parsed.rows
            # A full page may not be the last: a draft that entered the window before the offset
            # pushed the later ones down. Only a short page, at or past the total, ends the run.
            short = parsed.rows < (parsed.limit or PAGE_SIZE)
            last = short and next_offset >= first_total and anomaly is None
            # After a lower total no offset of this pass can be trusted (a draft may have moved
            # below it): the page clears the resume, and the retry reads the window again from
            # the unchanged cursor (re-review, finding 5).
            yield Page(
                records=parsed.records,
                rejected=parsed.rejected,
                cursor=done if last else None,
                resume=None
                if last or anomaly is not None
                else {**window, "offset": next_offset, "total": first_total},
                available=parsed.total,
                validators=validators,
            )
            if anomaly is not None:
                raise SourceError(anomaly)
            if last:
                return
            offset = next_offset


def _lower_total(since: datetime, offset: int, total: int, first_total: int) -> str:
    return (
        f"ietf drafts since {since}: total {total} at offset {offset} is below {first_total}, "
        "the total of the run's first page"
    )


register(IetfConnector())
