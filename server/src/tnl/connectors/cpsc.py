"""The CPSC recalls connector: one list of recalls from a date, in one page.

One request is ``GET https://www.saferproducts.gov/RestWebServices/Recall?format=json&
RecallDateStart=YYYY-MM-DD`` (the start is honoured: checked 2026-12-01, a window of 11 days gave
the 7 recalls of 25 November and nothing older). The answer is one JSON list with no paging and no
total, so it is one page. The list has no end bound: a recall dated after today is stored with the
rest.

The request begins 14 days before the cursor's day, because the source adds and corrects recalls
after the date they carry; storing is idempotent, so the overlap costs bytes only. A first run
begins ``first_lookback_days`` (config, default 7) before today. Cursor: ``{"date": <yesterday>}``
on the page, so it never passes yesterday and never moves back; a window that begins today leaves
it as it is. There is no resume: a run is one request.

An empty list is believed only for a window of at most two days (yesterday and today). A longer
window has had recalls in every week of the capture, so an empty list is a page with a warning and
no cursor, which makes the run ``partial`` and the next window longer; it must not make the next
run skip the days between the cursor and yesterday (P9). An answer that is not a list (an HTML
page, JSON that stops half way, an error document with HTTP 200) is a ``SourceError``; a row that
cannot be converted is a rejected row, kept whole. ``BudgetExhaustedError`` passes through
unchanged (P8).

A recall is a statement of need: the evidence is its first hazard text, with ``cpsc`` as author.
A recall with no hazard text is stored without evidence.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from tnl.config import Settings
from tnl.connectors.base import (
    MAX_EMPTY_WINDOW_DAYS,
    SourceError,
    convert_rows,
    iso_day,
    lookback_of,
    register,
)
from tnl.fetch.client import Fetcher
from tnl.ids import ids_from_text
from tnl.ingest import Evidence, Page, RawRecord, Rejected

API_URL = "https://www.saferproducts.gov/RestWebServices/Recall"
OVERLAP = timedelta(days=14)
MAX_WARNING_CHARS = 300

# --- parsing --------------------------------------------------------------------------------


def _rows(payload: bytes | str) -> list[Mapping[str, Any]]:
    """The recalls of one answer. Raises ``SourceError`` unless it is a JSON list (P9).

    An empty list is a valid answer here (the caller decides what it means); an object (an
    error document, which may come with HTTP 200), an HTML page or JSON that stops half way is
    an error, never an empty page. An entry that is not an object is kept whole as ``{"row": ..}``.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    if not isinstance(data, list):
        said = None
        if isinstance(data, Mapping):
            said = data.get("Message") or data.get("message") or data.get("error")
        if isinstance(said, str) and said.strip():
            raise SourceError(f"the API answered: {' '.join(said.split())[:MAX_WARNING_CHARS]}")
        raise SourceError("the answer is not a list: not a CPSC answer")
    return [row if isinstance(row, Mapping) else {"row": row} for row in data]


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    return convert_rows(_rows(payload), to_record)


def _names(raw: Mapping[str, Any], key: str) -> list[str]:
    """The non-empty ``Name`` of every entry of a list field (the field may be missing)."""
    entries = raw.get(key)
    if not isinstance(entries, list):
        return []
    found = [str(e.get("Name") or "").strip() for e in entries if isinstance(e, Mapping)]
    return [name for name in found if name]


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    recall_id = raw["RecallID"]
    if isinstance(recall_id, bool) or not str(recall_id).strip().isdigit():
        raise ValueError(f"RecallID is not a number: {recall_id!r}")
    external_id = str(recall_id).strip()
    title = str(raw["Title"])
    if not title.strip():
        raise ValueError("Title is empty")
    url = str(raw["URL"])
    if not url.startswith("https://"):
        raise ValueError(f"URL is not an https address: {url!r}")
    try:
        recalled = datetime.fromisoformat(str(raw["RecallDate"]).strip())
    except ValueError:
        raise ValueError(f"RecallDate is not a time: {raw['RecallDate']!r}") from None
    published_at = recalled.replace(tzinfo=UTC) if recalled.tzinfo is None else recalled
    hazards, injuries = _names(raw, "Hazards"), _names(raw, "Injuries")
    parts = [
        str(raw.get("Description") or "").strip(),
        f"Hazards: {'; '.join(hazards)}" if hazards else "",
        f"Injuries: {'; '.join(injuries)}" if injuries else "",
    ]
    body = "\n\n".join(part for part in parts if part)
    return RawRecord(
        external_id=external_id,
        kind="recall",
        url=url,
        title=title,
        body=body,
        published_at=published_at.astimezone(UTC),
        ids=(("cpsc", external_id),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        evidence=Evidence(quote=hazards[0], author_key="cpsc") if hazards else None,
        raw=raw,
    )


# --- paging ---------------------------------------------------------------------------------


class CpscConnector:
    name = "cpsc_recalls"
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
        begin = read_to - OVERLAP if read_to else today - lookback
        whole = {"date": yesterday.isoformat()} if begin <= yesterday else None
        label = f"cpsc {begin}..{today}"

        result = await fetcher.get(
            API_URL, params={"format": "json", "RecallDateStart": begin.isoformat()}
        )
        try:
            rows = _rows(result.body)
        except SourceError as exc:
            raise SourceError(f"{label}: {exc}") from exc
        etag, modified = result.validators
        validators = ((result.cache_key, etag, modified),) if etag or modified else ()

        if not rows and (today - begin).days > MAX_EMPTY_WINDOW_DAYS:
            yield Page(
                warnings=(
                    f"{label}: no recalls for a window of {(today - begin).days + 1} days; "
                    "the cursor stays",
                ),
                available=0,
                validators=validators,
            )
            return
        records, rejected = convert_rows(rows, to_record)
        yield Page(
            records=records,
            rejected=rejected,
            cursor=whole,
            available=len(rows),
            validators=validators,
        )


register(CpscConnector())
