"""The NSF awards connector: one window of award dates, read by offset until its count.

One request is ``GET http://api.nsf.gov/services/v1/awards.json?dateStart=MM/DD/YYYY&
dateEnd=MM/DD/YYYY&offset=N&rpp=25&printFields=...``. The plan starts a window at offset 1 (see
below for what the captures say); the offset of the next request is the offset of this one plus
the page's record count. ``printFields`` is sent as the plan wrote it, but the API ignores it and
answers every field of an award (capture of 2026-12-01); the whole row is the raw record.

The window ends today and begins seven days before the cursor's day: an award is published
some days after the date it carries, and storing is idempotent, so the overlap costs requests
only. A first run starts ``first_lookback_days`` (config, default 7) before today. Cursor:
``{"date": <yesterday>}``, on the window's last page only. Resume, on every page but the last:
``{"from", "to", "offset", "total"}``. The window, cursor, resume and the end by the first
page's count are :func:`tnl.connectors.base.date_window_pages`, shared with bioRxiv and NIH.

The API counts one award more than it serves: two windows (the capture of 28 to 30 November,
read at offsets 1 and 2, and the first live run over 24 November to 1 December) each had
``totalCount`` one above the awards served from offset 1 on. The award 2700344 (dated 29
November) is served by the eight-day window and was not by the three-day one, so the likely cause
is that the API counts ``offset`` from 0 and offset 1 skips the window's first award. That was
not tried: no request at offset 0 was allowed. Until it is, an empty page after a served one
ends the window with a warning that names both counts, the run is ``partial``, and the overlap
(which moves the window every day) reads the skipped award in a later run. An empty first page
under a count, an answer without a count and an error document are failures (P9).
``BudgetExhaustedError`` passes through (P8).
"""

from __future__ import annotations

import json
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
from tnl.ids import ids_from_text
from tnl.ingest import Obs, Page, RawRecord, Rejected

API_URL = "http://api.nsf.gov/services/v1/awards.json"
AWARD_URL = "https://www.nsf.gov/awardsearch/showAward?AWD_ID="
PAGE_SIZE = 25
FIELDS = "id,title,abstractText,date,startDate,fundProgramName,awardeeName,estimatedTotalAmt"
OVERLAP = timedelta(days=7)
MAX_WARNING_CHARS = 300


# --- parsing --------------------------------------------------------------------------------


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _notice(*documents: Any) -> str | None:
    """The text of an error notification of the API, wherever the answer put it."""
    for document in documents:
        notes = document.get("serviceNotification") if isinstance(document, Mapping) else None
        if isinstance(notes, list) and notes:
            first = notes[0]
            text = first.get("notificationMessage") if isinstance(first, Mapping) else first
            return " ".join(str(text).split())[:MAX_WARNING_CHARS]
    return None


def parse_page(payload: bytes | str) -> WindowAnswer:
    """One answer of the API. Raises ``SourceError`` unless it is a page or an empty window (P9).

    An error notification with HTTP 200, an answer without ``metadata.totalCount`` and an
    ``award`` that is not a list are errors, never an empty page.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    response = data.get("response") if isinstance(data, Mapping) else None
    notice = _notice(data, response)
    if notice is not None:
        raise SourceError(f"the API answered: {notice}")
    if not isinstance(response, Mapping):
        raise SourceError("the answer has no response object: not an NSF awards answer")
    meta = response.get("metadata")
    total = _int(meta.get("totalCount")) if isinstance(meta, Mapping) else None
    if total is None or total < 0:
        raise SourceError("the answer has no metadata.totalCount: not an NSF awards answer")
    awards = response.get("award")
    if awards is None and total == 0:
        awards = []  # a window with no award at all may leave the list out
    if not isinstance(awards, list):
        raise SourceError("the answer has no award list")
    rows = [row if isinstance(row, Mapping) else {"row": row} for row in awards]
    records, rejected = convert_rows(rows, to_record)
    return WindowAnswer(
        total=total,
        rows=len(rows),
        records=records,
        rejected=rejected,
        empty_window=not rows and total == 0,
    )


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    page = parse_page(payload)
    return page.records, page.rejected


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    award_id = str(raw["id"]).strip()
    if not award_id.isdigit():
        raise ValueError(f"id is not a number: {raw['id']!r}")
    title = str(raw["title"])
    if not title.strip():
        raise ValueError("title is empty")
    body = str(raw.get("abstractText") or "")
    try:
        published_at = datetime.strptime(str(raw["date"]).strip(), "%m/%d/%Y").replace(tzinfo=UTC)
    except ValueError:
        raise ValueError(f"date is not MM/DD/YYYY: {raw['date']!r}") from None

    observations: list[Obs] = []
    program = raw.get("fundProgramName")
    if isinstance(program, str) and program.strip():
        observations.append(Obs(kind="program", value=program.strip(), only_on_change=True))
    amount = raw.get("estimatedTotalAmt")
    if amount is not None and str(amount).strip():
        try:
            number = float(str(amount).strip())
        except ValueError:
            raise ValueError(f"amount is not a number: {amount!r}") from None
        observations.append(Obs(kind="amount", value_num=number, only_on_change=True))
    return RawRecord(
        external_id=award_id,
        kind="award",
        url=f"{AWARD_URL}{award_id}",
        title=title,
        body=body,
        published_at=published_at,
        ids=(("nsf_award", award_id),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        observations=tuple(observations),
        raw=raw,
    )


# --- paging ---------------------------------------------------------------------------------


def _mdy(value: date) -> str:
    return value.strftime("%m/%d/%Y")


class NsfConnector:
    name = "nsf_awards"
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
        async def get(begin: date, end: date, offset: int) -> FetchResult:
            # The URL as the capture sent it (the fetcher percent-encodes the query).
            return await fetcher.get(
                f"{API_URL}?dateStart={_mdy(begin)}&dateEnd={_mdy(end)}"
                f"&offset={offset}&rpp={PAGE_SIZE}&printFields={FIELDS}"
            )

        pages = date_window_pages(
            label="nsf",
            partition={},
            cursor=cursor,
            resume=resume,
            now=now,
            lookback=lookback_of(config),
            overlap=OVERLAP,
            first_offset=1,
            get=get,
            parse=parse_page,
            nothing="no awards",
            short_tail_ends_window=True,
        )
        async for page in pages:
            yield page


register(NsfConnector())
