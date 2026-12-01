"""The Hacker News connector: the front page, in one request, one page, no cursor.

One request is ``GET https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=100``. The
capture of 2026-12-01 shows that the front page is 30 stories (``nbHits`` 30, ``nbPages`` 1), so
one answer holds all of it. The listing says what is on the front page now and cannot be asked
for an earlier hour: a poll that was missed cannot be made up. So this is a snapshot source
(``snapshot = True``): every page has ``cursor = None`` and ``resume = None``, and a cursor or
resume left by anything else is ignored.

The front page is never empty. An answer with no ``hits`` list, or with an empty one, is a
``SourceError`` and never an ``ok`` run with no items (P9); an answer that says it has more than
one page is stored, with a page warning, so that the run is ``partial``. A row that cannot be
converted is a rejected row, kept whole. ``BudgetExhaustedError`` passes through unchanged (P8).

A story is ``kind = "story"`` with the id ``("hn", objectID)``. Its own ``url`` is its page on
Hacker News; the address it points to (absent for a text post) is not the record's address but
a link, ``("discusses", scheme, value)`` for each id of that address. Its points and comments
are observations, written only when they change.
"""

from __future__ import annotations

import html
import json
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from typing import Any

from tnl.config import Settings
from tnl.connectors.base import SourceError, convert_rows, register
from tnl.fetch.client import Fetcher
from tnl.ids import ids_from_text, ids_from_url
from tnl.ingest import Obs, Page, RawRecord, Rejected
from tnl.scrapers.extraction import html_to_text

API_URL = "https://hn.algolia.com/api/v1/search"
PAGE_SIZE = 100
ITEM_URL = "https://news.ycombinator.com/item?id="
MAX_WARNING_CHARS = 300

# --- parsing --------------------------------------------------------------------------------


def _answer(payload: bytes | str) -> tuple[list[Mapping[str, Any]], int]:
    """The rows of one answer and its page count. Raises ``SourceError`` unless it has ``hits``.

    An empty ``hits`` list is returned as it is; the caller decides that it is an error.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    hits = data.get("hits") if isinstance(data, Mapping) else None
    if not isinstance(hits, list):
        shown = json.dumps(data)[:MAX_WARNING_CHARS]
        raise SourceError(f"the answer has no list of hits: {shown}")
    pages = data.get("nbPages")
    count = pages if isinstance(pages, int) and not isinstance(pages, bool) else 1
    return [row if isinstance(row, Mapping) else {"row": row} for row in hits], count


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    rows, _ = _answer(payload)
    return convert_rows(rows, to_record)


def _text(markup: Any) -> str:
    """The plain text of a field that holds HTML, entities included."""
    if not isinstance(markup, str):
        return ""
    return html_to_text(html.unescape(markup) if "<" not in markup else markup)


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    story_id = raw["objectID"]
    if not isinstance(story_id, str) or not story_id.isdigit():
        raise ValueError(f"objectID is not a number in a string: {story_id!r}")
    title = html.unescape(str(raw["title"]))
    if not title.strip():
        raise ValueError("title is empty")
    created = raw["created_at_i"]
    if isinstance(created, bool) or not isinstance(created, int):
        raise ValueError(f"created_at_i is not a number: {created!r}")
    published_at = datetime.fromtimestamp(created, UTC)
    body = _text(raw.get("story_text"))
    target = raw.get("url")
    if target is not None and not isinstance(target, str):
        raise ValueError(f"url is not a string: {target!r}")
    discusses = ids_from_url(target) if target and target.strip() else []
    observations = tuple(
        Obs(kind=kind, value_num=float(count), only_on_change=True)
        for kind, count in (("points", raw.get("points")), ("comments", raw.get("num_comments")))
        if isinstance(count, int | float) and not isinstance(count, bool)
    )
    return RawRecord(
        external_id=story_id,
        kind="story",
        url=f"{ITEM_URL}{story_id}",
        title=title,
        body=body,
        published_at=published_at,
        ids=(("hn", story_id),),
        links=(
            *(("discusses", scheme, value) for scheme, value in discusses),
            *(("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")),
        ),
        observations=observations,
        raw=raw,
    )


# --- paging ---------------------------------------------------------------------------------


class HackerNewsConnector:
    name = "hackernews"
    snapshot = True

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
        result = await fetcher.get(
            API_URL, params={"tags": "front_page", "hitsPerPage": str(PAGE_SIZE)}
        )
        try:
            rows, answer_pages = _answer(result.body)
        except SourceError as exc:
            raise SourceError(f"hacker news front page: {exc}") from exc
        if not rows:
            raise SourceError("hacker news front page: the answer holds no story (P9)")
        etag, modified = result.validators
        validators = ((result.cache_key, etag, modified),) if etag or modified else ()
        warnings = (
            (
                f"hacker news front page: the answer says it has {answer_pages} pages; "
                "only the first was read",
            )
            if answer_pages > 1
            else ()
        )
        records, rejected = convert_rows(rows, to_record)
        yield Page(
            records=records,
            rejected=rejected,
            available=len(rows),
            warnings=warnings,
            validators=validators,
        )


register(HackerNewsConnector())
