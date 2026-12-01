"""The arXiv connector: preprints of the listed categories, newest first.

One request is ``GET /api/query?search_query=cat:A OR cat:B ...&sortBy=submittedDate
&sortOrder=descending&start=N&max_results=200``. The categories come from the config as named
groups of at most 12 (``[source.config.groups]``) and the groups are read one after another;
a group is the connector's partition.

Cursor: ``{"groups": {<group>: <ISO time of the newest "published" read for that group>}}``.
It moves for one group only on that group's last page, and then it is written whole, with the
other groups' entries as they were. Resume, on every page but the run's last:
``{"group", "start", "newest", "since", "query", "total"}``: the group, the offset of the next
request, the newest "published" seen in this group so far, the date at which the group's window
ends, the search the offset belongs to and the highest total the group reported so far in the
run (a resume made under another search is ignored, as is one that names a group the config no
longer has, or one at an offset with no total).

A group ends when a page holds an entry published more than ``OVERLAP_DAYS`` before the
group's cursor (or, for a group never read, more than ``first_lookback_days`` before now), or
when the next offset reaches the ``totalResults`` of that same page: papers that arrive during
the run push the old tail down past the first page's total, so the first total is not the end
(final review, finding 1). A listing read newest first by offset only grows at the top and
in between, so a later total is never legitimately lower: arXiv sometimes answers a page with
no entries or a wrong total, and an empty page, a total lower than the highest one the group
reported or than the entries read so far (and so a first page with total 0) are failures of the
group, which move no cursor. The overlap is there because arXiv announces a
paper days after the date it was submitted, which is the date ``published`` carries: a strict
cursor would lose the late ones. Storing is idempotent, so the overlap costs requests only.
Paging newest first by offset can repeat a paper when new ones arrive meanwhile (P5), never
skip one.

A group that fails (an error answer, or an answer that is not the expected feed) is a warning
on a page of its own; its cursor entry stays as it was and the other groups go on. When every
group the run attempted failed, the run ends with a ``SourceError`` after those pages.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import feedparser

from tnl.config import Settings
from tnl.connectors.base import (
    SourceError,
    convert_rows,
    raise_if_every_partition_failed,
    register,
)
from tnl.fetch.client import BudgetExhaustedError, Fetcher, FetchError
from tnl.ids import ids_from_text, normalize_id
from tnl.ingest import Obs, Page, RawRecord, Rejected

API_URL = "https://export.arxiv.org/api/query"
PAGE_SIZE = 200
MAX_GROUP_CATEGORIES = 12
OVERLAP_DAYS = 5
DEFAULT_LOOKBACK_DAYS = 7
MAX_WARNING_CHARS = 300

_CATEGORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
_ABS_ID = re.compile(r"^https?://(?:www\.)?arxiv\.org/abs/(?P<id>.+?)(?:v(?P<version>\d+))?$")
_ERROR_ENTRY = "/api/errors"
# Fields of a feedparser entry that are derived from others (parsed times, markup details).
_DERIVED = ("_parsed", "_detail")


@dataclass(frozen=True)
class ParsedPage:
    total: int  # opensearch:totalResults
    rows: int  # entries on the page, converted or not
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


def _row(entry: Mapping[str, Any]) -> dict[str, Any]:
    """The source record as plain JSON: the entry without its derived fields."""
    kept = {
        key: value
        for key, value in entry.items()
        if key != "guidislink" and not key.endswith(_DERIVED)
    }
    plain: dict[str, Any] = json.loads(json.dumps(kept, default=str))
    return plain


def _int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def parse_page(payload: bytes | str) -> ParsedPage:
    """One answer of the API. Raises ``SourceError`` unless it is an arXiv feed (P9).

    The feed must carry ``opensearch:totalResults``; a feed without it, an error entry of the
    API, or XML that stops half way is an error, never an empty page.
    """
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    feed = feedparser.parse(data)  # bytes: a str would be read as a URL or a file name
    problem = feed.get("bozo_exception") if feed.get("bozo") else None
    if problem is not None and not isinstance(problem, feedparser.CharacterEncodingOverride):
        raise SourceError(f"the answer is not a complete feed: {type(problem).__name__}")
    total = _int(feed.feed.get("opensearch_totalresults"))
    if total is None:
        raise SourceError("the answer has no opensearch:totalResults: not an arXiv API feed")
    entries = list(feed.entries)
    for entry in entries:
        if _ERROR_ENTRY in str(entry.get("id", "")):
            detail = " ".join(str(entry.get("summary", "")).split())[:MAX_WARNING_CHARS]
            raise SourceError(f"the API answered with an error entry: {detail}")
    records, rejected = convert_rows([_row(e) for e in entries], to_record)
    return ParsedPage(total=total, rows=len(entries), records=records, rejected=rejected)


def parse(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer."""
    page = parse_page(payload)
    return page.records, page.rejected


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    entry_id = str(raw["id"])
    found = _ABS_ID.match(entry_id.strip())
    arxiv_id = normalize_id("arxiv", found.group("id")) if found else None
    if found is None or arxiv_id is None:
        raise ValueError(f"not an arXiv abs id: {entry_id!r}")
    version = found.group("version")
    title = str(raw["title"])
    body = str(raw.get("summary") or "")
    published = _when(raw["published"])
    if published is None:
        raise ValueError(f"published is not a time with a zone: {raw['published']!r}")

    ids = [("arxiv", arxiv_id)]
    doi = raw.get("arxiv_doi")
    if isinstance(doi, str) and doi.strip():
        ids.append(("doi", doi.strip()))
    tags = [str(t["term"]) for t in raw.get("tags") or [] if t.get("term")]
    primary = (raw.get("arxiv_primary_category") or {}).get("term") or (tags[0] if tags else None)
    return RawRecord(
        external_id=arxiv_id,
        kind="preprint",
        url=f"https://arxiv.org/abs/{arxiv_id}",
        title=title,
        body=body,
        authors=tuple(str(a["name"]) for a in raw.get("authors") or [] if a.get("name")),
        published_at=published,
        ids=tuple(ids),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        observations=(
            Obs(
                kind="categories",
                value={"primary": primary, "all": tags},
                only_on_change=True,
            ),
        ),
        version=f"v{version}" if version else None,
        raw=raw,
    )


# --- config, cursor and resume --------------------------------------------------------------


def groups_of(config: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """The category groups of the config, in its order; a bad one is a ``SourceError``."""
    raw = config.get("groups")
    if not isinstance(raw, Mapping) or not raw:
        raise SourceError("config error: [source.config.groups] must name at least one group")
    groups: dict[str, tuple[str, ...]] = {}
    for name, categories in raw.items():
        if not isinstance(categories, list | tuple) or not categories:
            raise SourceError(f"config error: group {name} must list its categories")
        if len(categories) > MAX_GROUP_CATEGORIES:
            raise SourceError(
                f"config error: group {name} has {len(categories)} categories, "
                f"at most {MAX_GROUP_CATEGORIES} are allowed"
            )
        bad = [c for c in categories if not isinstance(c, str) or not _CATEGORY.match(c)]
        if bad:
            raise SourceError(f"config error: group {name} has invalid categories: {bad!r}")
        if len(set(categories)) != len(categories):
            raise SourceError(f"config error: group {name} lists a category twice")
        groups[str(name)] = tuple(categories)
    return groups


def _lookback(config: Mapping[str, Any]) -> timedelta:
    days = config.get("first_lookback_days", DEFAULT_LOOKBACK_DAYS)
    if isinstance(days, bool) or not isinstance(days, int | float) or days <= 0:
        raise SourceError(f"config error: first_lookback_days must be positive, not {days!r}")
    return timedelta(days=days)


def _search(categories: tuple[str, ...]) -> str:
    return " OR ".join(f"cat:{c}" for c in categories)


def _cursor_entries(cursor: Mapping[str, Any] | None) -> dict[str, Any]:
    """The cursor's group entries as stored, so that they are written back unchanged."""
    groups = cursor.get("groups") if isinstance(cursor, Mapping) else None
    return dict(groups) if isinstance(groups, Mapping) else {}


@dataclass(frozen=True)
class _Position:
    index: int  # of the group to read first
    start: int
    newest: datetime | None
    since: datetime | None
    total: int | None  # the highest total the group reported so far in the run


def _position(resume: Mapping[str, Any] | None, searches: Mapping[str, str]) -> _Position:
    """Where an unfinished run goes on; a resume that does not fit the config is ignored (P3)."""
    begin = _Position(0, 0, None, None, None)
    if not isinstance(resume, Mapping):
        return begin
    name = resume.get("group")
    start = resume.get("start")
    if (
        not isinstance(name, str)
        or name not in searches
        or resume.get("query") != searches[name]
        or isinstance(start, bool)
        or not isinstance(start, int)
        or start < 0
    ):
        return begin
    newest, since, total = resume.get("newest"), resume.get("since"), resume.get("total")
    if (newest is not None and _when(newest) is None) or (
        since is not None and _when(since) is None
    ):
        return begin
    if total is not None and (isinstance(total, bool) or not isinstance(total, int) or total < 1):
        return begin
    if start > 0 and total is None:
        return begin  # an offset without the total it was read under cannot be trusted
    return _Position(list(searches).index(name), start, _when(newest), _when(since), total)


def _resume(
    name: str,
    query: str,
    start: int,
    newest: datetime | None,
    since: datetime | None,
    total: int | None,
) -> dict[str, Any]:
    return {
        "group": name,
        "query": query,
        "start": start,
        "newest": None if newest is None else newest.isoformat(),
        "since": None if since is None else since.isoformat(),
        "total": total,
    }


# --- paging ---------------------------------------------------------------------------------


class ArxivConnector:
    name = "arxiv"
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
        groups = groups_of(config)
        lookback = _lookback(config)
        searches = {name: _search(categories) for name, categories in groups.items()}
        names = list(groups)
        entries = _cursor_entries(cursor)  # the whole cursor: every group, unchanged
        where = _position(resume, searches)
        attempted: list[str] = []
        failed: list[str] = []

        for index in range(where.index, len(names)):
            name = names[index]
            query = searches[name]
            attempted.append(name)
            following = (
                None
                if index == len(names) - 1
                else _resume(names[index + 1], searches[names[index + 1]], 0, None, None, None)
            )
            first = index == where.index
            start = where.start if first else 0
            newest = where.newest if first else None
            most = where.total if first else None  # the highest total the group reported
            known = _when(entries.get(name))
            since = (where.since if first else None) or (
                known - timedelta(days=OVERLAP_DAYS) if known else now - lookback
            )

            while True:
                problem: str | None = None
                try:
                    result = await fetcher.get(
                        API_URL,
                        params={
                            "search_query": query,
                            "sortBy": "submittedDate",
                            "sortOrder": "descending",
                            "start": str(start),
                            "max_results": str(PAGE_SIZE),
                        },
                    )
                    parsed = parse_page(result.body)
                    if parsed.rows == 0:
                        raise SourceError(
                            f"an empty page at start {start} (totalResults {parsed.total})"
                        )
                    if parsed.total < start + parsed.rows or (
                        most is not None and parsed.total < most
                    ):
                        raise SourceError(
                            f"totalResults is {parsed.total} at start {start} with "
                            f"{parsed.rows} entries (the group has reported {most})"
                        )
                except BudgetExhaustedError:
                    raise  # P8: never a warning; the run closes as partial and is deferred
                except (FetchError, SourceError) as exc:
                    problem = f"group {name}: {exc}"[:MAX_WARNING_CHARS]
                if problem is not None:
                    failed.append(name)
                    # The group's cursor entry stays as it was; the next group goes on.
                    yield Page(warnings=(problem,), resume=following)
                    break

                most = parsed.total if most is None else max(most, parsed.total)
                times = [r.published_at for r in parsed.records if r.published_at is not None]
                if times:  # a date in the future must not move the cursor past now
                    newest = max([min(max(times), now), *([newest] if newest else [])])
                next_start = start + parsed.rows
                # The listing's end is the one this page reports: papers that arrived since the
                # group's first page pushed the old tail down, past that page's total.
                last = (bool(times) and min(times) < since) or next_start >= parsed.total

                whole: dict[str, Any] | None = None
                if last and newest is not None:
                    entries[name] = max(newest, known or newest).isoformat()
                if last:
                    whole = {"groups": dict(entries)}
                etag, modified = result.validators
                validators = ((result.cache_key, etag, modified),) if etag or modified else ()
                yield Page(
                    records=parsed.records,
                    rejected=parsed.rejected,
                    cursor=whole,
                    resume=following
                    if last
                    else _resume(name, query, next_start, newest, since, most),
                    available=parsed.total,
                    validators=validators,
                )
                if last:
                    break
                start = next_start

        raise_if_every_partition_failed(attempted, failed)


register(ArxivConnector())
