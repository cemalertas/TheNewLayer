"""The Federal Register connector: rules and proposed rules of a window of publication dates.

One request is ``GET https://www.federalregister.gov/api/v1/documents.json?
conditions[type][]=RULE&conditions[type][]=PRORULE&conditions[publication_date][gte]=D&
conditions[publication_date][lte]=D&order=oldest&per_page=100&page=N`` with the nine ``fields[]``
the connector reads. The plan's request named no ``fields[]`` and no upper date. The default
fields of the capture (2026-12-01) leave out ``effective_on`` and ``comments_close_on``, so they
are asked for; and the window ends today (P4), so ``lte`` is today. A document is a trigger, not
a statement of need: it has no evidence row.

The window begins on the cursor's day (inclusive, P6; a first run begins ``first_lookback_days``
before today, config, default 7) and ends today. Cursor: ``{"date": <yesterday>}``, on the
window's last page only; it never passes yesterday, so every day is read once more after it has
closed, and it never moves back. A window that begins today leaves the cursor as it is. Resume,
on every page but the last: ``{"from", "page", "read"}``, the window's first day, the next page
and the rows of the window read before it (``read`` extends the plan's shape by ruling, so that
a resumed window checks its count exactly). One whose dates do not read, whose start is in the
future or more than a year back, whose page is not a whole number from 1 to ``MAX_PAGES`` or
that has no ``read`` is ignored and the run starts from the cursor (P3).

The listing is oldest first, so a document published while the run is going is appended and read
(or read again tomorrow, for it is today's). The read goes on while the answer carries
``next_page_url``. An answer without it ends the read only when it is a short page, and only when
the rows read in the window (counted across a resume by ``read``) meet its
``count``: a short last page that leaves the count unmet is kept, then the run fails with the
cursor where it was and no resume, so the next run reads the window again (final review,
finding 3). A full page never ends the read: the next page is asked for, and only an empty one
ends it, and only when its ``count`` is more than 0 and not more than the rows read before it.
An empty page under any other count (after a page that was read, it first clears the resume,
as the IETF connector does for a total that fell), a first page that counts documents and
lists none, and more than ``MAX_PAGES`` pages are failures (P9).

An answer for a window with no documents is ``{"description": ..., "count": 0}``, with no
``results``. It is believed when every closed day of the window (from its start to yesterday) is a
Saturday or a Sunday: nothing is published on those days, and the cursor moves to yesterday. Any
other empty window is a page with a warning and no cursor, so the run is ``partial`` and the next
window is longer: the same empty answer would be a wrong one, and it must not make the next run
skip the days between the cursor and yesterday.

An answer that is not the API's (not JSON, no ``count``, an error document with HTTP 200) is a
``SourceError``; a row that cannot be converted (a type other than Rule and Proposed Rule, no
``document_number``, a date that does not read) is a rejected row, kept whole.
``BudgetExhaustedError`` passes through unchanged (P8).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from tnl.config import Settings
from tnl.connectors.base import (
    MAX_WINDOW_DAYS,
    SourceError,
    convert_rows,
    iso_day,
    lookback_of,
    register,
)
from tnl.fetch.client import Fetcher
from tnl.ids import ids_from_text
from tnl.ingest import Obs, Page, RawRecord, Rejected

API_URL = "https://www.federalregister.gov/api/v1/documents.json"
TYPES = ("RULE", "PRORULE")
FIELDS = (
    "title",
    "type",
    "abstract",
    "document_number",
    "html_url",
    "publication_date",
    "effective_on",
    "comments_close_on",
    "agencies",
)
PAGE_SIZE = 100
MAX_PAGES = 200  # 20,000 documents in one window: a listing that never ends
MAX_WARNING_CHARS = 300
_KINDS = {"Rule": "rule", "Proposed Rule": "proposed_rule"}
_FIXED_QUERY = urlencode(
    [("conditions[type][]", t) for t in TYPES] + [("fields[]", f) for f in FIELDS]
)
LISTING = f"{API_URL}?{_FIXED_QUERY}"

# --- parsing --------------------------------------------------------------------------------


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class Answer:
    """One answer of the API."""

    count: int  # the window's count, as this answer says it
    rows: int  # documents on the page, converted or not
    records: list[RawRecord]
    rejected: list[Rejected]
    has_next: bool  # the answer carries a ``next_page_url``


def parse_page(payload: bytes | str) -> Answer:
    """One answer. Raises ``SourceError`` unless it is a page, or an empty window (P9).

    An answer with no ``count`` (an error document with HTTP 200 among them) and a ``results``
    that is not a list are errors. An answer with a count and no ``results`` is a page with no
    row: the API answers an empty window so.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    if not isinstance(data, Mapping):
        raise SourceError("the answer is not an object: not a Federal Register answer")
    count = _int(data.get("count"))
    if count is None or count < 0:
        said = data.get("message") or data.get("error") or data.get("errors")
        if said:
            text = said if isinstance(said, str) else json.dumps(said)
            raise SourceError(f"the API answered: {' '.join(text.split())[:MAX_WARNING_CHARS]}")
        raise SourceError("the answer has no count: not a Federal Register answer")
    results = data.get("results", [])
    if not isinstance(results, list):
        raise SourceError("the answer has no results list")
    rows = [row if isinstance(row, Mapping) else {"row": row} for row in results]
    records, rejected = convert_rows(rows, to_record)
    following = data.get("next_page_url")
    return Answer(
        count=count,
        rows=len(rows),
        records=records,
        rejected=rejected,
        has_next=isinstance(following, str) and bool(following.strip()),
    )


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    page = parse_page(payload)
    return page.records, page.rejected


def _date_observation(raw: Mapping[str, Any], name: str) -> Obs | None:
    value = raw.get(name)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} is not a date: {value!r}")
    return Obs(kind=name, value=value.strip(), only_on_change=True)


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    number = str(raw["document_number"]).strip()
    if not number:
        raise ValueError("document_number is empty")
    kind = _KINDS.get(str(raw["type"]))
    if kind is None:
        raise ValueError(f"type is neither Rule nor Proposed Rule: {raw['type']!r}")
    title = str(raw["title"])
    if not title.strip():
        raise ValueError("title is empty")
    url = str(raw["html_url"])
    if not url.startswith("https://"):
        raise ValueError(f"html_url is not an https address: {url!r}")
    published = iso_day(raw["publication_date"])
    if published is None:
        raise ValueError(f"publication_date is not a date: {raw['publication_date']!r}")
    body = str(raw.get("abstract") or "")

    observations = [
        obs
        for name in ("effective_on", "comments_close_on")
        if (obs := _date_observation(raw, name)) is not None
    ]
    agencies = raw.get("agencies")
    if agencies is not None:
        if not isinstance(agencies, list):
            raise ValueError(f"agencies is not a list: {agencies!r}")
        names = [
            str(a.get("name") or a.get("raw_name") or "").strip()
            for a in agencies
            if isinstance(a, Mapping)
        ]
        if names := [n for n in names if n]:
            observations.append(Obs(kind="agencies", value=names, only_on_change=True))
    return RawRecord(
        external_id=number,
        kind=kind,
        url=url,
        title=title,
        body=body,
        published_at=datetime(published.year, published.month, published.day, tzinfo=UTC),
        ids=(("fr", number),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        observations=tuple(observations),
        raw=raw,
    )


# --- resume and the empty window ------------------------------------------------------------


def _position(resume: Mapping[str, Any] | None, today: date) -> tuple[date, int, int] | None:
    """Where an unfinished run goes on: the window's first day, the page and the rows read
    before it. A resume that does not fit is ignored (P3), and so is one without ``read``:
    the count of a window can only be checked with the rows it really read."""
    if not isinstance(resume, Mapping):
        return None
    begin, page, read = iso_day(resume.get("from")), resume.get("page"), resume.get("read")
    if begin is None or begin > today or (today - begin).days > MAX_WINDOW_DAYS:
        return None
    if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= MAX_PAGES:
        return None
    if isinstance(read, bool) or not isinstance(read, int) or read < 0:
        return None
    return begin, page, read


def _closed_days_are_weekend(begin: date, yesterday: date) -> bool:
    """True when no day from ``begin`` to ``yesterday`` can have had a publication."""
    days = (yesterday - begin).days + 1
    return all((begin + timedelta(days=n)).weekday() >= 5 for n in range(max(days, 0)))


# --- paging ---------------------------------------------------------------------------------


class FederalRegisterConnector:
    name = "federal_register"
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
        today = now.astimezone(UTC).date()
        yesterday = today - timedelta(days=1)
        read_to = iso_day(cursor.get("date")) if isinstance(cursor, Mapping) else None
        if read_to is not None:
            read_to = min(read_to, yesterday)  # a cursor from the future is not trusted

        where = _position(resume, today)
        # ``read``: the rows of the window before the page asked for, carried by the resume.
        begin, page, read = where if where else ((read_to or today - lookback), 1, 0)
        # Every day up to yesterday is closed when the window is read to its end.
        whole = {"date": yesterday.isoformat()} if begin <= yesterday else None
        label = f"federal register {begin}..{today}"

        while True:
            if page > MAX_PAGES:
                raise SourceError(f"{label}: more than {MAX_PAGES} pages")
            result = await fetcher.get(
                LISTING,
                params={
                    "conditions[publication_date][gte]": begin.isoformat(),
                    "conditions[publication_date][lte]": today.isoformat(),
                    "order": "oldest",
                    "per_page": str(PAGE_SIZE),
                    "page": str(page),
                },
            )
            try:
                answer = parse_page(result.body)
            except SourceError as exc:
                raise SourceError(f"{label} at page {page}: {exc}") from exc
            etag, modified = result.validators
            validators = ((result.cache_key, etag, modified),) if etag or modified else ()

            if answer.rows == 0:
                if page == 1 and answer.count > 0:
                    raise SourceError(
                        f"{label}: the answer counts {answer.count} documents, no row"
                    )
                if page > 1 and not 0 < answer.count <= read:
                    # The rows read are not the window's count: a resume that points where the
                    # listing has nothing now would fail every retry. A page with no record, no
                    # cursor and no resume clears it, so the next run starts from the cursor.
                    yield Page(available=answer.count, validators=validators, resume=None)
                    raise SourceError(
                        f"{label}: an empty page {page} under a count of {answer.count}"
                    )
                if page == 1 and not _closed_days_are_weekend(begin, yesterday):
                    # An answer of nothing for days on which documents are published is more
                    # likely a wrong answer; the cursor must not jump over those days.
                    yield Page(
                        warnings=(
                            f"{label}: no documents for a window of {(today - begin).days + 1} "
                            "days; the cursor stays",
                        ),
                        available=0,
                        validators=validators,
                    )
                    return
                # An empty window of closed weekend days, or the empty page that ends a read.
                yield Page(cursor=whole, available=answer.count, validators=validators)
                return
            # A full page never ends the read, whatever the answer says of the next one.
            last = not answer.has_next and answer.rows < PAGE_SIZE
            read += answer.rows
            if last and answer.count > read:
                # A short last page that leaves the count unmet has not read the window to its
                # end: the page is kept, the cursor stays and the resume is cleared, so the
                # next run reads the window again from the cursor.
                yield Page(
                    records=answer.records,
                    rejected=answer.rejected,
                    available=answer.count,
                    validators=validators,
                )
                raise SourceError(
                    f"{label}: page {page} ends the listing with {read} of {answer.count} "
                    "documents read"
                )
            yield Page(
                records=answer.records,
                rejected=answer.rejected,
                cursor=whole if last else None,
                resume=None
                if last
                else {"from": begin.isoformat(), "page": page + 1, "read": read},
                available=answer.count,
                validators=validators,
            )
            if last:
                return
            page += 1


register(FederalRegisterConnector())
