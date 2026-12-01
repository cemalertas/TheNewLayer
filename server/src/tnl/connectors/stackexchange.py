"""The Stack Exchange connector: questions of a list of sites, oldest first, paged by key.

One request is ``GET https://api.stackexchange.com/2.3/questions?site=<site>&order=asc&
sort=creation&fromdate=<epoch>&pagesize=100&page=<n>&filter=withbody`` (plus ``key`` when
``stackexchange_key`` is set, and to that host only). The ``sites`` of the config (the site
parameter of the API: ``electronics``, ``robotics``, ...) are read one after the other; a site is
the connector's partition.

Cursor: ``{"sites": {<site>: <epoch of the last question read>}}``. A listing read oldest first
with no end bound pages by key (P5): after every page the site's entry moves to the creation date
of that page's last question, and the next request starts there, inclusive (P6), so a question
that shares the second is read again and costs nothing. The entry never moves back and never
passes now. A page whose rows all share the request's own second cannot move the start: the next
request keeps ``fromdate`` and asks for the following ``page``. A site never read starts
``first_lookback_days`` (config, default 7) before now; when nothing at all is found, its entry
becomes the start of that window, which is only what was read. Every page carries the whole
cursor: the entries of the other sites (also those the config no longer lists) are copied
unchanged (P1).

Resume, on every page but the run's last: ``{"site", "fromdate", "page"}``: the site and the
position of the next request (a site's first page: ``{"site"}``). One that names a site the
config no longer has, whose position does not read, or whose ``fromdate`` is before that site's
cursor entry, is ignored and the run starts from the cursor (P3).

A read ends on an answer with ``has_more`` false and fewer than a full page of rows. A full page
never ends it, whatever ``has_more`` says: the next request is made and an answer with fewer rows
ends the read. An answer that says ``has_more`` and has no row, rows out of order, and more than
``MAX_SITE_PAGES`` pages are failures of the site. An error document with
HTTP 200 (``error_id``, ``error_message``) and an answer with no ``items`` list are failures too
(P9); a row that cannot be converted is a rejected row, kept whole.

A site that fails is a warning on a page of its own, and the other sites go on (P8); its entry
stays as the pages before the failure left it. When every site the run attempted failed, the run
ends with a ``SourceError`` after those pages. ``BudgetExhaustedError`` (the fetcher's 12 requests
an hour, or a 429) is never a warning. An answer that carries ``backoff``, or a
``quota_remaining`` of 5 or less (300 requests a day anonymously, 10,000 with a key), is yielded
as a page first (P7); then ``BudgetExhaustedError`` is raised, for the ``backoff`` seconds or until
the next UTC midnight, when the quota is renewed, whichever is longer.

The key never leaves ``api.stackexchange.com``: it is a query parameter of that host's requests,
the fetcher hides it in every error and in the validators' cache key, and the connector hides it
once more in a warning.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from tnl.config import Settings
from tnl.connectors.base import (
    SourceError,
    convert_rows,
    lookback_of,
    raise_if_every_partition_failed,
    register,
)
from tnl.fetch.client import BudgetExhaustedError, Fetcher, FetchError, redact
from tnl.ids import ids_from_text, ids_from_url
from tnl.ingest import Evidence, Obs, Page, RawRecord, Rejected
from tnl.scrapers.extraction import html_to_text

API_URL = "https://api.stackexchange.com/2.3/questions"
PAGE_SIZE = 100
LOW_QUOTA = 5  # this many requests left, or fewer: stop for the day
MAX_SITE_PAGES = 200  # 20,000 questions of one site in one run: a listing that never ends
MAX_WARNING_CHARS = 300
MAX_BODY_CHARS = 20_000
QUOTE_BODY_CHARS = 1_000

_SITE = re.compile(r"^[a-z0-9][a-z0-9.-]*$")

# --- parsing --------------------------------------------------------------------------------


def _whole(value: Any) -> int | None:
    """A whole number (not a bool), else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class Answer:
    """One answer of the API."""

    rows: int  # questions on the page, converted or not
    records: list[RawRecord]
    rejected: list[Rejected]
    has_more: bool
    dates: list[int]  # the creation dates of the rows that have one, in the answer's order
    backoff: int | None  # seconds the API asks to wait before the next request
    quota_remaining: int | None


def parse_page(payload: bytes | str) -> Answer:
    """One answer. Raises ``SourceError`` unless it is a page of questions (P9).

    An error document (HTTP 200 with ``error_id``), an answer with no ``items`` list or no
    ``has_more`` and rows whose creation dates are not in order are errors, never an empty page.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    if not isinstance(data, Mapping):
        raise SourceError("the answer is not an object: not a Stack Exchange answer")
    items, has_more = data.get("items"), data.get("has_more")
    if not isinstance(items, list) or not isinstance(has_more, bool):
        said = data.get("error_message") or data.get("error_name")
        if isinstance(said, str) and said.strip():
            raise SourceError(f"the API answered: {' '.join(said.split())[:MAX_WARNING_CHARS]}")
        raise SourceError("the answer has no items list and has_more: not a Stack Exchange answer")
    rows = [row if isinstance(row, Mapping) else {"row": row} for row in items]
    dates = [d for row in rows if (d := _whole(row.get("creation_date"))) is not None]
    if dates != sorted(dates):
        raise SourceError("the questions are not in order of their creation date")
    records, rejected = convert_rows(rows, to_record)
    backoff = _whole(data.get("backoff"))
    return Answer(
        rows=len(rows),
        records=records,
        rejected=rejected,
        has_more=has_more,
        dates=dates,
        backoff=backoff if backoff is not None and backoff > 0 else None,
        quota_remaining=_whole(data.get("quota_remaining")),
    )


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    answer = parse_page(payload)
    return answer.records, answer.rejected


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    number = _whole(raw["question_id"])
    if number is None:
        raise ValueError(f"question_id is not a whole number: {raw['question_id']!r}")
    url = str(raw["link"])
    if not url.startswith("https://"):
        raise ValueError(f"link is not an https address: {url!r}")
    own = next((value for scheme, value in ids_from_url(url) if scheme == "se"), None)
    if own is None or own.rpartition(":")[2] != str(number):
        raise ValueError(f"link is not the page of question {number}: {url!r}")
    site = own.rpartition(":")[0]
    created = _whole(raw["creation_date"])
    if created is None:
        raise ValueError(f"creation_date is not a whole number: {raw['creation_date']!r}")
    title = html.unescape(str(raw["title"]))
    if not title.strip():
        raise ValueError("title is empty")
    body = html_to_text(str(raw.get("body") or ""))[:MAX_BODY_CHARS]
    owner = raw.get("owner")
    user = _whole(owner.get("user_id")) if isinstance(owner, Mapping) else None
    observations = [
        Obs(kind=kind, value_num=float(count), only_on_change=True)
        for kind, field_name in (
            ("score", "score"),
            ("views", "view_count"),
            ("answers", "answer_count"),
        )
        if (count := _whole(raw.get(field_name))) is not None
    ]
    start = body[:QUOTE_BODY_CHARS]
    return RawRecord(
        external_id=own,
        kind="question",
        url=url,
        title=title,
        body=body,
        published_at=datetime.fromtimestamp(created, UTC),
        ids=(("se", own),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        observations=tuple(observations),
        evidence=Evidence(
            quote=f"{title}\n\n{start}" if start else title,
            author_key=f"se:{site}:{user}" if user is not None else None,
        ),
        raw=raw,
    )


# --- config, cursor and resume --------------------------------------------------------------


def sites_of(config: Mapping[str, Any]) -> list[str]:
    """The sites of the config, in its order; a bad list is a ``SourceError``."""
    raw = config.get("sites")
    if not isinstance(raw, list | tuple) or not raw:
        raise SourceError("config error: sites must list at least one site")
    bad = [s for s in raw if not isinstance(s, str) or not _SITE.match(s)]
    if bad:
        raise SourceError(f"config error: invalid sites: {bad!r}")
    if len(set(raw)) != len(raw):
        raise SourceError("config error: a site is listed twice")
    return list(raw)


def _entries(cursor: Mapping[str, Any] | None) -> dict[str, Any]:
    """The cursor's site entries as stored, so that they are written back unchanged."""
    sites = cursor.get("sites") if isinstance(cursor, Mapping) else None
    return dict(sites) if isinstance(sites, Mapping) else {}


def _epoch(value: Any, now_s: int) -> int | None:
    """An entry read as a time; one from the future is not trusted."""
    seconds = _whole(value)
    return None if seconds is None or seconds < 0 else min(seconds, now_s)


@dataclass(frozen=True)
class _Position:
    index: int  # of the site to read first
    fromdate: int | None  # of the next request; None: start the site from its cursor entry
    page: int


def _position(resume: Mapping[str, Any] | None, sites: list[str], now_s: int) -> _Position:
    """Where an unfinished run goes on; a resume that does not fit the config is ignored (P3)."""
    begin = _Position(0, None, 1)
    if not isinstance(resume, Mapping):
        return begin
    name = resume.get("site")
    if not isinstance(name, str) or name not in sites:
        return begin
    index = sites.index(name)
    fromdate = resume.get("fromdate")
    if fromdate is None:
        return _Position(index, None, 1)
    page = _whole(resume.get("page"))
    seconds = _whole(fromdate)
    if (
        seconds is None
        or not 0 <= seconds <= now_s
        or page is None
        or not 1 <= page <= MAX_SITE_PAGES
    ):
        return begin
    return _Position(index, seconds, page)


def _next_midnight(now: datetime) -> datetime:
    return datetime.combine(now.date() + timedelta(days=1), time.min, UTC)


# --- paging ---------------------------------------------------------------------------------


class StackExchangeConnector:
    name = "stackexchange"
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
        sites = sites_of(config)
        lookback_s = int(lookback_of(config).total_seconds())
        now = now.astimezone(UTC)
        now_s = int(now.timestamp())
        entries = _entries(cursor)  # the whole cursor: every site, unchanged
        where = _position(resume, sites, now_s)
        attempted: list[str] = []
        failed: list[str] = []

        for index in range(where.index, len(sites)):
            site = sites[index]
            attempted.append(site)
            following = None if index == len(sites) - 1 else {"site": sites[index + 1]}
            known = _epoch(entries.get(site), now_s)
            if (
                index == where.index
                and where.fromdate is not None
                and where.fromdate >= (known or 0)
            ):
                from_, page = where.fromdate, where.page
            else:
                from_, page = (known if known is not None else now_s - lookback_s), 1
            window_start = from_
            reads = 0

            while True:
                problem: str | None = None
                try:
                    if reads >= MAX_SITE_PAGES:
                        raise SourceError(f"more than {MAX_SITE_PAGES} pages")
                    reads += 1
                    params = {
                        "site": site,
                        "order": "asc",
                        "sort": "creation",
                        "fromdate": str(from_),
                        "pagesize": str(PAGE_SIZE),
                        "page": str(page),
                        "filter": "withbody",
                    }
                    if settings.stackexchange_key:
                        params["key"] = settings.stackexchange_key
                    result = await fetcher.get(API_URL, params=params)
                    answer = parse_page(result.body)
                    if answer.has_more and answer.rows == 0:
                        raise SourceError("the answer has more questions and lists none")
                except BudgetExhaustedError:
                    raise  # P8: never a warning; the run closes as partial and is deferred
                except (FetchError, SourceError) as exc:
                    problem = redact(f"site {site}: {exc}")[:MAX_WARNING_CHARS]
                if problem is not None:
                    failed.append(site)
                    # The entry stays as the pages before this one left it; the next site goes on.
                    yield Page(warnings=(problem,), resume=following)
                    break

                etag, modified = result.validators
                validators = ((result.cache_key, etag, modified),) if etag or modified else ()
                # A full page never ends the read, whatever has_more says.
                ends = not answer.has_more and answer.rows < PAGE_SIZE
                last = min(answer.dates[-1], now_s) if answer.dates else None
                # The entry never moves back and never passes now (also a stored one that does).
                current = _epoch(entries.get(site), now_s)
                moved = current if last is None else max(current or 0, last)
                if moved is None and ends:
                    moved = window_start  # nothing found: only the window was read
                if moved is not None:
                    entries[site] = moved
                if ends:
                    onward = None
                else:
                    onward = (last, 1) if last is not None and last > from_ else (from_, page + 1)
                yield Page(
                    records=answer.records,
                    rejected=answer.rejected,
                    cursor={"sites": dict(entries)},
                    resume=following
                    if onward is None
                    else {
                        "site": site,
                        "fromdate": onward[0],
                        "page": onward[1],
                    },
                    available=answer.rows,
                    validators=validators,
                )

                wait = 0.0
                if answer.backoff is not None:
                    wait = float(answer.backoff)
                if answer.quota_remaining is not None and answer.quota_remaining <= LOW_QUOTA:
                    wait = max(wait, (_next_midnight(now) - now).total_seconds())
                if wait > 0:  # P7: the page above is stored first; this is the deferral
                    why = (
                        f"asks for a pause of {answer.backoff} s"
                        if answer.quota_remaining is None or answer.quota_remaining > LOW_QUOTA
                        else f"has {answer.quota_remaining} requests left of its quota"
                    )
                    raise BudgetExhaustedError(
                        f"Stack Exchange {why}", url=API_URL, retry_in_s=wait
                    )
                if onward is None:
                    break
                from_, page = onward

        raise_if_every_partition_failed(attempted, failed)


register(StackExchangeConnector())
