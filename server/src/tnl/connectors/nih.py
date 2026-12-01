"""The NIH RePORTER connector: one window of dates added, POSTed and read by offset.

One request is ``POST https://api.reporter.nih.gov/v2/projects/search`` with the JSON
``{"criteria": {"date_added": {"from_date": D, "to_date": D}}, "offset": N, "limit": 500,
"sort_field": "date_added", "sort_order": "asc"}``, the dates as ``YYYY-MM-DD``. The first
offset is 0; the offset of the next request is the offset of this one plus the page's record
count. ``meta.total`` is the window's count (``Page.available``).

The window ends today and begins seven days before the cursor's day: a project is added some
days after the date it carries, and storing is idempotent, so the overlap costs requests only.
A first run starts ``first_lookback_days`` (config, default 7) before today. Cursor:
``{"date": <yesterday>}``, on the window's last page only. Resume, on every page but the last:
``{"from", "to", "offset", "total"}``. The window, cursor, resume and the end by the first page's
total are :func:`tnl.connectors.base.date_window_pages`, shared with bioRxiv and NSF.

``date_added`` has no zone ("2026-11-28T17:03:58" in the capture); it is read as UTC. Many
projects share one ``date_added`` (all 114 of the capture's window do), so the order inside a
timestamp is the source's: a project can be repeated or missed by a read of one run, and the
overlap reads it again the next day. An empty page under a total, an answer without ``meta`` and
``results`` and an error document are failures (P9). ``BudgetExhaustedError`` passes through
unchanged (P8).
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

API_URL = "https://api.reporter.nih.gov/v2/projects/search"
PROJECT_URL = "https://reporter.nih.gov/project-details/"
PAGE_SIZE = 500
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


def parse_page(payload: bytes | str) -> WindowAnswer:
    """One answer of the API. Raises ``SourceError`` unless it is a page or an empty window (P9).

    An error document with HTTP 200, an answer without ``meta.total`` and a ``results`` that is
    not a list are errors, never an empty page.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    meta = data.get("meta") if isinstance(data, Mapping) else None
    if not isinstance(meta, Mapping):
        said = data.get("message") or data.get("error") if isinstance(data, Mapping) else None
        if isinstance(said, str) and said.strip():
            raise SourceError(f"the API answered: {' '.join(said.split())[:MAX_WARNING_CHARS]}")
        raise SourceError("the answer has no meta: not a RePORTER answer")
    total = _int(meta.get("total"))
    if total is None or total < 0:
        raise SourceError("the answer has no meta.total: not a RePORTER answer")
    results = data.get("results")
    if not isinstance(results, list):
        raise SourceError("the answer has no results list")
    rows = [row if isinstance(row, Mapping) else {"row": row} for row in results]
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
    appl_id = str(raw["appl_id"]).strip()
    if not appl_id.isdigit():
        raise ValueError(f"appl_id is not a number: {raw['appl_id']!r}")
    title = raw["project_title"]
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"project_title is empty: {title!r}")
    body = str(raw.get("abstract_text") or "")
    try:
        added = datetime.fromisoformat(str(raw["date_added"]).strip())
    except ValueError:
        raise ValueError(f"date_added is not a time: {raw['date_added']!r}") from None
    published_at = added.replace(tzinfo=UTC) if added.tzinfo is None else added.astimezone(UTC)

    observations: list[Obs] = []
    activity = raw.get("activity_code")
    if isinstance(activity, str) and activity.strip():
        observations.append(Obs(kind="activity_code", value=activity.strip(), only_on_change=True))
    amount = raw.get("award_amount")
    if amount is not None and str(amount).strip():
        try:
            number = float(str(amount).strip())
        except ValueError:
            raise ValueError(f"award_amount is not a number: {amount!r}") from None
        observations.append(Obs(kind="amount", value_num=number, only_on_change=True))
    return RawRecord(
        external_id=appl_id,
        kind="award",
        url=f"{PROJECT_URL}{appl_id}",
        title=title,
        body=body,
        published_at=published_at,
        ids=(("nih_appl", appl_id),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        observations=tuple(observations),
        raw=raw,
    )


# --- paging ---------------------------------------------------------------------------------


class NihConnector:
    name = "nih_reporter"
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
            body = {
                "criteria": {
                    "date_added": {"from_date": begin.isoformat(), "to_date": end.isoformat()}
                },
                "offset": offset,
                "limit": PAGE_SIZE,
                "sort_field": "date_added",
                "sort_order": "asc",
            }
            return await fetcher.post_json(API_URL, body)

        pages = date_window_pages(
            label="nih",
            partition={},
            cursor=cursor,
            resume=resume,
            now=now,
            lookback=lookback_of(config),
            overlap=OVERLAP,
            first_offset=0,
            get=get,
            parse=parse_page,
            nothing="no projects",
        )
        async for page in pages:
            yield page


register(NihConnector())
