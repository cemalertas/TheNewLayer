"""The IETF drafts connector: an open window of times, read by offset in ``id`` order."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tests.connectors.support import drain, fixture, make_fetcher, pages_of
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.connectors.base import SourceError
from tnl.connectors.ietf import IetfConnector, parse, parse_page
from tnl.db import Database
from tnl.db.models import Item, ItemId, Observation, Source, SourceRun
from tnl.fetch.client import BudgetExhaustedError, FetchError
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

HOST = "datatracker.ietf.org"
MARGIN = timedelta(hours=1)
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"  # the connector sends the Z; a naive time reads as UTC


def ago(**kwargs: float) -> datetime:
    return NOW - timedelta(**kwargs)


def draft(n: int, when: datetime, *, rev: str = "00", title: str | None = None) -> dict[str, Any]:
    return {
        "id": 1000 + n,
        "name": f"draft-acme-w{n}",
        "rev": rev,
        "title": title or f"Draft {n}",
        "abstract": f"   Abstract of draft {n}.\n",
        "time": when,
    }


def render(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "time": row["time"].strftime(TIME_FORMAT)}


@dataclass
class FakeIetf:
    """The API as a mock transport: ``drafts`` is the whole table; a request selects the drafts
    whose ``time`` is at or after ``time__gte``, in ``id`` order, and serves at most ``size`` of
    them from ``offset``. ``before_answer`` is called with the request's number (from 0) first,
    so that a test can change the table while a run is reading it."""

    drafts: list[dict[str, Any]]
    size: int = 5
    before_answer: Callable[[int], None] | None = None
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def seen(self) -> list[tuple[datetime, int]]:
        return [
            (
                datetime.strptime(r.url.params["time__gte"], TIME_FORMAT).replace(tzinfo=UTC),
                int(r.url.params["offset"]),
            )
            for r in self.requests
        ]

    @property
    def names(self) -> list[str]:
        """The draft names of every page served, in order, with repeats."""
        return self._names

    _names: list[str] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.before_answer is not None:
            self.before_answer(len(self.requests))
        self.requests.append(request)
        params = request.url.params
        assert params["order_by"] == "id" and params["type"] == "draft"
        since = datetime.strptime(params["time__gte"], TIME_FORMAT).replace(tzinfo=UTC)
        rows = sorted((d for d in self.drafts if d["time"] >= since), key=lambda d: d["id"])
        offset, limit = int(params["offset"]), int(params["limit"])
        chosen = rows[offset : offset + min(self.size, limit)]
        self._names.extend(d["name"] for d in chosen)
        body = {
            "meta": {"limit": min(self.size, limit), "offset": offset, "total_count": len(rows)},
            "objects": [render(d) for d in chosen],
        }
        return httpx.Response(200, content=json.dumps(body).encode())


def table(count: int, when: datetime | None = None) -> list[dict[str, Any]]:
    return [draft(n, when or ago(hours=3)) for n in range(1, count + 1)]


async def drained(handler: Any, **kwargs: Any) -> tuple[list[Page], BaseException | None]:
    return await drain("ietf_drafts", HOST, handler, **kwargs)


async def pages(handler: Any, **kwargs: Any) -> list[Page]:
    return await pages_of("ietf_drafts", HOST, handler, **kwargs)


def envelope(rows: list[Any], total: int) -> bytes:
    return json.dumps({"meta": {"total_count": total, "offset": 0}, "objects": rows}).encode()


def cursor_at(when: datetime) -> dict[str, Any]:
    return {"time": when.isoformat()}


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("ietf_page.json"))
    assert rejected == []
    assert [r.external_id for r in records] == [
        "draft-ietf-idr-flowspec-nvo3",
        "draft-ietf-netmod-sub-intf-vlan-model",
        "draft-ietf-ccamp-layer1-types",
    ]
    first = records[0]
    assert first.kind == "draft"
    assert first.ids == (("ietf", "draft-ietf-idr-flowspec-nvo3"),)
    assert first.url == "https://datatracker.ietf.org/doc/draft-ietf-idr-flowspec-nvo3/"
    assert first.title.startswith("BGP Dissemination of Flow Specification Rules")
    assert first.body.lstrip().startswith("This draft specifies a Border Gateway Protocol")
    assert first.published_at == datetime(2026, 11, 30, 19, 10, 5, tzinfo=UTC)
    assert first.version == "25"
    assert first.observations == () and first.links == ()
    assert first.raw is not None and first.raw["id"] == 66360
    assert [r.version for r in records] == ["25", "19", "20"]


def test_the_envelope_gives_the_total_and_the_row_count() -> None:
    page = parse_page(fixture("ietf_page.json"))
    assert (page.total, page.rows, page.empty_window) == (136, 3, False)


def test_ietf_revision_is_a_version_of_the_same_item() -> None:
    old = draft(1, ago(days=5), rev="00")
    new = draft(1, ago(hours=1), rev="01", title="Draft 1, revised")
    (first,), _ = parse(envelope([render(old)], 1))
    (second,), _ = parse(envelope([render(new)], 1))
    assert (first.external_id, first.ids) == (second.external_id, second.ids)
    assert first.external_id == "draft-acme-w1" and first.ids == (("ietf", "draft-acme-w1"),)
    assert (first.version, second.version) == ("00", "01")
    assert first.url == second.url


def test_a_name_that_ends_like_a_revision_gives_the_id_of_ids_from_url() -> None:
    # normalize_id("ietf") drops a trailing -NN; the id must agree with what a pasted address gives.
    (record,), _ = parse(
        envelope([render({**draft(1, ago(hours=1)), "name": "draft-acme-w1-03"})], 1)
    )
    assert record.ids == (("ietf", "draft-acme-w1"),) and record.external_id == "draft-acme-w1-03"


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = render(draft(1, ago(hours=1)))
    row["title"] = "Follow-up of https://arxiv.org/abs/2502.00001"
    row["abstract"] = "Extends arXiv:2501.01234v2, code at github.com/acme/widget."
    (record,), _ = parse(envelope([row], 1))
    wanted = ids_from_text(f"{record.title}\n{record.body}")
    assert len(wanted) == 3
    assert record.links == tuple(("mentions", scheme, value) for scheme, value in wanted)


def test_an_answer_that_counts_nothing_is_an_empty_window() -> None:
    page = parse_page(envelope([], 0))
    assert (page.total, page.rows, page.empty_window) == (0, 0, True)


def test_missing_envelope_raises_source_error() -> None:
    for payload in (
        b"<html>Service unavailable</html>",
        b"",
        b"null",
        b"[]",
        b"{}",
        b'{"objects": []}',  # no meta
        b'{"meta": [], "objects": []}',
        b'{"meta": {}, "objects": []}',  # no total
        b'{"meta": {"total_count": "many"}, "objects": []}',
        b'{"meta": {"total_count": true}, "objects": []}',
        b'{"meta": {"total_count": -1}, "objects": []}',
        b'{"meta": {"total_count": 5}}',  # no objects
        b'{"meta": {"total_count": 1}, "objects": {"name": "draft-a"}}',
        b'{"meta": {"total_count": 1}, "objects": [{"name": "draft-a", "rev": "0"',  # cut off
    ):
        with pytest.raises(SourceError):
            parse(payload)


def test_error_document_raises_source_error() -> None:
    # An error text with HTTP 200 is never an empty page. The shape is assumed, as the capture
    # holds no error answer: an answer without meta is refused, with its message when it has one.
    with pytest.raises(SourceError, match="Invalid filter"):
        parse(json.dumps({"error": "Invalid filter"}).encode())
    with pytest.raises(SourceError, match="no meta"):
        parse(json.dumps({"status": 400}).encode())


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows = [render(draft(n, ago(hours=1))) for n in (1, 2, 3, 4, 5, 6, 7)]
    del rows[1]["name"]
    rows[2]["name"] = "rfc9999"
    rows[3]["rev"] = " "
    rows[4]["title"] = ""
    rows[5]["time"] = "yesterday"
    rows.append("not a row")  # type: ignore[arg-type]
    records, rejected = parse(envelope(rows, len(rows)))
    assert [r.external_id for r in records] == ["draft-acme-w1", "draft-acme-w7"]
    assert len(rejected) == 6
    assert rejected[0].raw["title"] == "Draft 2"  # the whole row
    assert "name" in rejected[0].reason and "draft name" in rejected[1].reason
    assert "rev" in rejected[2].reason and "title" in rejected[3].reason
    assert "time" in rejected[4].reason
    assert rejected[5].raw == {"row": "not a row"}


# --- config and registry ---------------------------------------------------------------------


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = FakeIetf(table(3))
    for config in ({"first_lookback_days": 0}, {"first_lookback_days": "7"}):
        result, error = await drained(fake, config=config)
        assert isinstance(error, SourceError) and "config error" in str(error)
        assert result == [] and fake.requests == []


def test_the_registry_row_is_valid_and_registered() -> None:
    (entry,) = [e for e in load_registry() if e.connector == "ietf_drafts"]
    assert entry.key == "ietf_drafts" and entry.interval_s == 12 * 3600
    assert entry.hosts == ("datatracker.ietf.org",)
    assert entry.planned is None and entry.blocked is None
    assert isinstance(CONNECTORS["ietf_drafts"], IetfConnector)
    assert IetfConnector().snapshot is False


# --- the request -----------------------------------------------------------------------------


async def test_ietf_every_request_carries_the_window_start_and_order_by_id() -> None:
    fake = FakeIetf(table(12, ago(minutes=30)))
    when = ago(hours=5)
    await pages(fake, cursor=cursor_at(when))
    assert len(fake.requests) == 3
    for request in fake.requests:
        assert request.method == "GET" and request.url.scheme == "https"
        assert request.url.host == HOST and request.url.path == "/api/v1/doc/document/"
        params = request.url.params
        assert params["type"] == "draft" and params["order_by"] == "id"
        assert params["limit"] == "100" and params["format"] == "json"
        assert params["time__gte"] == (when - MARGIN).strftime(TIME_FORMAT)  # the same each time
        assert request.headers["user-agent"] == "tnl/0.1" and request.content == b""
        assert "order_by=time" not in str(request.url)  # refused with HTTP 400


async def test_ietf_window_start_is_the_cursor_time_minus_an_hour_inclusive() -> None:
    since = ago(hours=5) - MARGIN
    edge = draft(1, since)  # exactly at the window start: read (inclusive, P6)
    before = draft(2, since - timedelta(seconds=1))
    fake = FakeIetf([edge, before])
    await pages(fake, cursor=cursor_at(ago(hours=5)))
    assert fake.names == ["draft-acme-w1"]


async def test_first_run_looks_back_seven_days_and_the_config_can_change_it() -> None:
    fake = FakeIetf(table(3))
    await pages(fake)
    assert fake.seen[0] == (NOW - timedelta(days=7), 0)
    fake = FakeIetf(table(3))
    await pages(fake, config={"first_lookback_days": 2})
    assert fake.seen[0] == (NOW - timedelta(days=2), 0)


async def test_an_unreadable_cursor_is_a_first_run() -> None:
    for cursor in ({"time": "yesterday"}, {"time": 5}, {}, {"time": None}, {"date": "2026-11-30"}):
        fake = FakeIetf(table(3))
        await pages(fake, cursor=cursor)
        assert fake.seen[0][0] == NOW - timedelta(days=7), cursor


async def test_a_cursor_in_the_future_is_not_trusted() -> None:
    fake = FakeIetf(table(3, ago(minutes=10)))
    result = await pages(fake, cursor=cursor_at(NOW + timedelta(days=3)))
    assert fake.seen[0][0] == NOW - MARGIN
    assert result[-1].cursor == cursor_at(NOW)


# --- paging ----------------------------------------------------------------------------------


async def test_pages_until_exhausted() -> None:
    fake = FakeIetf(table(12), size=5)  # 12 drafts, 5 a page
    result = await pages(fake)
    assert [o for _, o in fake.seen] == [0, 5, 10]  # no request at 12
    assert [len(p.records) for p in result] == [5, 5, 2]
    assert {p.available for p in result} == {12}


async def test_a_full_last_page_is_followed_by_one_more_request_that_ends_the_run() -> None:
    # A full page may not be the last (see the test below): the next offset is asked for, and an
    # empty page at or past the total is the clean end, with the cursor.
    fake = FakeIetf(table(10), size=5)
    result = await pages(fake)
    assert [o for _, o in fake.seen] == [0, 5, 10]
    assert [len(p.records) for p in result] == [5, 5, 0]
    assert [p.cursor is None for p in result] == [True, True, False]
    assert result[-1].resume is None and result[-1].cursor == cursor_at(NOW)
    assert result[-1].warnings == () and result[-1].available == 10


async def test_a_draft_that_enters_the_window_before_the_offset_does_not_push_the_last_out() -> (
    None
):
    # Draft 0 is old and has the smallest id. Between the first and the second request it is
    # modified: it enters the window before the offset, and every later draft moves down by one.
    # The last draft (10) moves from index 9 to index 10, which a run that ended at the first
    # total (10) would never ask for. The last page is full, so the run asks for offset 10.
    drafts = [draft(0, ago(days=30)), *table(10)]
    fake = FakeIetf(drafts, size=5)

    def modify(request_number: int) -> None:
        if request_number == 1:
            drafts[0]["time"] = NOW + timedelta(minutes=1)

    fake.before_answer = modify
    result = await pages(fake)
    assert [o for _, o in fake.seen] == [0, 5, 10]
    assert {f"draft-acme-w{n}" for n in range(1, 11)} <= set(fake.names)  # draft 10 included
    assert result[-1].cursor == cursor_at(NOW) and result[-1].resume is None


async def test_a_resume_taken_at_the_total_asks_for_the_next_offset() -> None:
    # The run stopped after a full page that ended at the total (offset 10 of 10); meanwhile a
    # draft entered the window before that offset, so the last draft now sits at index 10.
    drafts = [draft(0, ago(hours=1)), *table(10, ago(hours=4))]
    fake = FakeIetf(drafts, size=5)
    resume = {
        "since": ago(days=1).isoformat(), "started": ago(hours=3).isoformat(),
        "offset": 10, "total": 10,
    }  # fmt: skip
    result = await pages(fake, resume=resume)
    assert [o for _, o in fake.seen] == [10]
    assert fake.names == ["draft-acme-w10"]
    assert result[-1].cursor == cursor_at(ago(hours=3))


async def test_a_short_page_in_the_middle_does_not_end_the_run() -> None:
    # A server that serves less than it was asked for: the offset follows the rows served.
    fake = FakeIetf(table(10), size=3)
    result = await pages(fake)
    assert [o for _, o in fake.seen] == [0, 3, 6, 9]
    assert [len(p.records) for p in result] == [3, 3, 3, 1]


async def test_the_offset_rises_by_the_pages_record_count_not_by_the_limit() -> None:
    fake = FakeIetf(table(10), size=3)
    await pages(fake)
    assert [o for _, o in fake.seen] == [0, 3, 6, 9]
    assert {r.url.params["limit"] for r in fake.requests} == {"100"}


async def test_ietf_full_page_of_one_timestamp_uses_an_offset() -> None:
    # Many drafts share one time (a batch of submissions): the window start stays, the offset
    # moves, and every draft is read once.
    fake = FakeIetf(table(12, ago(hours=2)), size=4)
    result = await pages(fake)
    assert {s for s, _ in fake.seen} == {NOW - timedelta(days=7)}
    assert [o for _, o in fake.seen] == [0, 4, 8, 12]  # the last page is full: one more
    assert sorted(fake.names) == sorted(f"draft-acme-w{n}" for n in range(1, 13))
    assert len({r.external_id for p in result for r in p.records}) == 12


async def test_the_cursor_is_the_run_start_on_the_last_page_only() -> None:
    fake = FakeIetf(table(12, ago(hours=1)), size=5)
    result = await pages(fake, cursor=cursor_at(ago(hours=12)))
    assert [p.cursor is None for p in result] == [True, True, False]
    assert result[-1].cursor == cursor_at(NOW)  # not the newest draft's time


async def test_the_cursor_never_moves_back() -> None:
    # A resume of an older run, whose start is before the stored cursor: the cursor stays put.
    fake = FakeIetf(table(3, ago(hours=1)))
    resume = {
        "since": ago(hours=6).isoformat(),
        "started": ago(hours=5).isoformat(),
        "offset": 0, "total": 3,
    }  # fmt: skip
    result = await pages(fake, cursor=cursor_at(ago(hours=2)), resume=resume)
    assert result[-1].cursor == cursor_at(ago(hours=2))


async def test_every_page_but_the_last_carries_resume_with_the_window_and_the_offset() -> None:
    fake = FakeIetf(table(12), size=5)
    when = ago(hours=12)
    result = await pages(fake, cursor=cursor_at(when))
    window = {"since": (when - MARGIN).isoformat(), "started": NOW.isoformat()}
    assert [p.resume is None for p in result] == [False, False, True]
    assert result[0].resume == {**window, "offset": 5, "total": 12}
    assert result[1].resume == {**window, "offset": 10, "total": 12}


async def test_resume_continues_where_the_last_page_stopped() -> None:
    fake = FakeIetf(table(12), size=5)
    first = (await pages(fake))[:1]
    stopped_at = first[-1].resume
    assert stopped_at is not None and stopped_at["offset"] == 5
    fake.requests.clear()
    result = await pages(fake, resume=stopped_at)
    assert [o for _, o in fake.seen] == [5, 10]
    assert result[-1].resume is None and result[-1].cursor is not None


async def test_ietf_resume_continues_the_same_window_at_its_offset() -> None:
    # The run stopped three hours ago and goes on now: it reads the window it began with, at the
    # offset it had; the cursor is that run's start, so what changed since is read next time.
    started, since = ago(hours=3), ago(hours=3, days=2)
    fake = FakeIetf(table(12, ago(hours=4)), size=5)
    resume = {"since": since.isoformat(), "started": started.isoformat(), "offset": 5, "total": 12}
    result = await pages(fake, cursor=cursor_at(ago(days=3)), resume=resume)
    assert fake.seen == [(since.replace(microsecond=0), 5), (since.replace(microsecond=0), 10)]
    assert result[-1].cursor == cursor_at(started)


async def test_a_resume_that_does_not_fit_is_ignored() -> None:
    cursor = cursor_at(ago(hours=12))
    good: dict[str, Any] = {
        "since": ago(hours=20).isoformat(), "started": ago(hours=2).isoformat(),
        "offset": 5, "total": 12,
    }  # fmt: skip
    bad: list[dict[str, Any]] = [
        {},
        {**good, "since": "2026-11-xx"},
        {**good, "started": "soon"},
        {**good, "since": 5},
        {**good, "since": ago(hours=1).isoformat()},  # begins after the run did
        {**good, "started": (NOW + timedelta(hours=1)).isoformat()},  # a start in the future
        {**good, "started": ago(days=9).isoformat(), "since": ago(days=10).isoformat()},  # old
        {**good, "offset": -1},
        {**good, "offset": "5"},
        {**good, "offset": True},
        {**good, "total": None},  # an offset without the total it was read under
        {**good, "total": 0},
        {**good, "total": "12"},
        {**good, "offset": 113},  # more than a page past its total
    ]
    for resume in bad:
        fake = FakeIetf(table(12), size=5)
        await pages(fake, cursor=cursor, resume=resume)
        assert fake.seen[0] == (NOW - timedelta(hours=13), 0), resume


async def test_drafts_appended_while_the_run_reads_are_read_to_the_end_of_the_list() -> None:
    # Drafts are appended while the window is read: a later page may say 16. The page at offset
    # 10 is full, so the run goes on to offset 15 and ends at the short page there; whatever was
    # modified after the run started is read again by the next run anyway.
    fake = FakeIetf(table(12), size=5)
    grown = False

    def append(request_number: int) -> None:
        nonlocal grown
        if request_number == 1 and not grown:
            grown = True
            fake.drafts.extend(draft(n, NOW + timedelta(minutes=1)) for n in range(13, 17))

    fake.before_answer = append
    result = await pages(fake)
    assert [o for _, o in fake.seen] == [0, 5, 10, 15]
    assert [len(p.records) for p in result] == [5, 5, 5, 1]
    assert [p.available for p in result] == [12, 16, 16, 16]
    assert result[-1].resume is None and result[-1].cursor == cursor_at(NOW)
    assert result[0].resume is not None and result[0].resume["total"] == 12  # the first total
    assert "draft-acme-w16" in fake.names
    # The next run, twelve hours later, from that cursor, reads the appended ones again.
    later = NOW + timedelta(hours=12)
    fake.requests.clear()
    fake._names.clear()
    await pages(fake, cursor=result[-1].cursor, now=later)
    assert fake.seen[0][0] == (NOW - MARGIN).replace(microsecond=0)
    assert {f"draft-acme-w{n}" for n in range(13, 17)} <= set(fake.names)


async def test_a_draft_modified_while_the_run_reads_is_not_skipped() -> None:
    # Draft 0 is old and has the smallest id. While the run is reading, it is modified: it enters
    # the window before the offset and pushes the rest down by one (one draft is read twice),
    # and no draft is skipped. Draft 0 itself is read by the next run.
    drafts = [draft(0, ago(days=30)), *table(12)]
    fake = FakeIetf(drafts, size=5)

    def modify(request_number: int) -> None:
        if request_number == 1:
            drafts[0]["time"] = NOW + timedelta(minutes=1)

    fake.before_answer = modify
    result = await pages(fake)
    read = fake.names
    assert {f"draft-acme-w{n}" for n in range(1, 13)} <= set(read)
    assert len(read) > len(set(read))  # a repeat, never a skip
    assert "draft-acme-w0" not in read
    later = NOW + timedelta(hours=12)
    fake.requests.clear()
    fake._names.clear()
    await pages(fake, cursor=result[-1].cursor, now=later)
    assert "draft-acme-w0" in fake.names


async def test_validators_use_the_cache_key_and_only_when_the_answer_has_some() -> None:
    plain = FakeIetf(table(1))
    assert (await pages(plain))[0].validators == ()

    def with_etag(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=plain(request).content,
            headers={"ETag": '"abc"', "Last-Modified": "Mon, 30 Nov 2026 10:00:00 GMT"},
        )

    result = await pages(with_etag)
    (url, etag, modified) = result[0].validators[0]
    assert url.startswith("https://datatracker.ietf.org/api/v1/doc/document/?")
    query = httpx.URL(url).params
    assert query["order_by"] == "id" and query["offset"] == "0"
    assert (etag, modified) == ('"abc"', "Mon, 30 Nov 2026 10:00:00 GMT")


# --- an answer that does not hold the records it counted ----------------------------------------


async def test_an_empty_answer_never_moves_the_cursor() -> None:
    # The datatracker says nothing in words: an honest empty window and a wrong answer look the
    # same, and about forty drafts change on a normal day. The cursor stays, the next window is
    # longer, and the page says so.
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope([], 0))

    for cursor in (None, cursor_at(ago(hours=12)), cursor_at(ago(days=1)), cursor_at(ago(days=30))):
        (page,) = await pages(answer, cursor=cursor)
        assert page.cursor is None and page.resume is None and list(page.records) == []
        assert len(page.warnings) == 1 and "no draft" in page.warnings[0]
        assert "the cursor stays" in page.warnings[0] and page.available == 0


async def test_an_empty_page_under_the_total_raises_source_error_after_the_pages_before_it() -> (
    None
):
    fake = FakeIetf(table(12), size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "5":
            return httpx.Response(200, content=envelope([], 12))
        return fake(request)

    result, error = await drained(answer)
    assert isinstance(error, SourceError) and "empty page at offset 5" in str(error)
    assert "12" in str(error)
    # P7: the page in hand is yielded first, and it moved no cursor.
    assert len(result) == 1 and result[0].cursor is None and result[0].resume is not None
    assert result[0].resume["offset"] == 5


async def test_an_empty_first_page_under_a_count_fails_and_moves_nothing() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope([], 40))

    result, error = await drained(answer, cursor=cursor_at(ago(hours=12)))
    assert isinstance(error, SourceError) and "empty page at offset 0" in str(error)
    assert result == []


async def test_a_later_page_with_a_lower_total_fails_the_run_after_yielding_its_drafts() -> None:
    fake = FakeIetf(table(12), size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(fake(request).content)
        if request.url.params["offset"] == "5":
            body["meta"]["total_count"] = 9  # rows never leave the window: this is wrong
        return httpx.Response(200, content=json.dumps(body).encode())

    result, error = await drained(answer)
    assert isinstance(error, SourceError) and "total 9" in str(error) and "12" in str(error)
    assert [len(p.records) for p in result] == [5, 5]  # the page in hand is kept
    assert all(p.cursor is None for p in result)
    # The obsolete total is not saved: the retry reads the window again from the cursor.
    assert result[1].resume is None


async def test_a_lower_total_on_a_page_with_drafts_does_not_survive_a_rebound() -> None:
    # Re-review, finding 5: draft 1 leaves the window after the first page (draft 3 moves
    # below the next offset), the page at offset 2 says total 3, and the run fails. Draft 1 then
    # comes back. The next run must not finish the window from the saved offset.
    drafts = table(4)
    fake = FakeIetf(list(drafts), size=2)

    def leave(request_number: int) -> None:
        if request_number == 1:
            fake.drafts.remove(drafts[0])

    fake.before_answer = leave
    cursor = cursor_at(ago(hours=12))
    result, error = await drained(fake, cursor=cursor)
    assert isinstance(error, SourceError) and "total 3" in str(error)
    fake.before_answer = None
    fake.drafts.insert(0, drafts[0])  # the total rebounds to 4
    stopped_at = result[-1].resume
    again = await pages(fake, cursor=cursor, resume=stopped_at)
    read = {r.external_id for p in [*result, *again] for r in p.records}
    assert drafts[2]["name"] in read  # draft 3, skipped by the shift, is read
    assert again[-1].cursor is not None


async def test_a_resume_under_a_total_that_fell_is_dropped_so_the_retry_can_succeed() -> None:
    # Final review finding 5: the run stopped at offset 3 of a total of 4, then the total fell
    # to 3. The answer at offset 3 is empty under 3. The run fails, but it must not leave the
    # resume tied to the obsolete total: the next run starts again from the cursor.
    fake = FakeIetf(table(3), size=5)
    cursor = cursor_at(ago(hours=12))
    resume = {
        "since": (ago(hours=12) - MARGIN).isoformat(), "started": ago(hours=1).isoformat(),
        "offset": 3, "total": 4,
    }  # fmt: skip
    result, error = await drained(fake, cursor=cursor, resume=resume)
    assert isinstance(error, SourceError) and "total 3" in str(error)
    assert len(result) == 1 and result[0].resume is None and result[0].cursor is None
    # The retry, from the cursor, reads the window again and ends it.
    again = await pages(fake, cursor=cursor, resume=result[0].resume)
    assert again[-1].cursor is not None and len(again[0].records) == 3


async def test_a_total_below_the_first_pages_rows_fails() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope([render(d) for d in table(3)], 2))

    result, error = await drained(answer)
    assert isinstance(error, SourceError) and "total 2" in str(error) and result == []


async def test_error_document_with_http_200_fails_the_run_and_moves_nothing() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"error": "Invalid filter value"}')

    result, error = await drained(answer, cursor=cursor_at(ago(hours=12)))
    assert isinstance(error, SourceError) and "Invalid filter value" in str(error)
    assert "offset 0" in str(error) and result == []


async def test_a_failure_on_a_later_page_hands_over_the_earlier_pages_and_the_resume() -> None:
    fake = FakeIetf(table(12), size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "10":
            return httpx.Response(500)
        return fake(request)

    result, error = await drained(answer)
    assert isinstance(error, FetchError) and not isinstance(error, BudgetExhaustedError)
    assert len(result) == 2 and all(p.cursor is None for p in result)
    assert result[-1].resume is not None and result[-1].resume["offset"] == 10


async def test_budget_exhausted_passes_through_with_its_delay() -> None:
    fake = FakeIetf(table(12), size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "5":
            return httpx.Response(429, headers={"Retry-After": "600"})
        return fake(request)

    result, error = await drained(answer)
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 600
    assert len(result) == 1 and result[0].warnings == ()


# --- end to end through run_source -------------------------------------------------------------


@pytest.fixture
def source_db(db: Database) -> Database:
    with db.write() as s:
        s.add(
            Source(
                key="ietf_drafts",
                name="IETF drafts",
                role="technology",
                connector="ietf_drafts",
                config={},
                state="active",
                interval_s=12 * 3600,
                created_at=NOW,
                hosts=["datatracker.ietf.org"],
            )
        )
    return db


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows = list(s.scalars(select(model)))
        s.expunge_all()
        return rows


def settings_in(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")


async def test_a_run_stores_every_draft_and_the_next_run_stores_nothing_again(
    source_db: Database, tmp_path: Path
) -> None:
    fake = FakeIetf(table(12, ago(minutes=30)), size=5)
    # (modified half an hour ago: still inside the next run window, which starts an hour before)
    fetcher = make_fetcher(fake, HOST)
    run = await intake.run_source(
        source_db, fetcher, settings_in(tmp_path), "ietf_drafts", clock=lambda: NOW
    )
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 3, 12)
    assert run.available == 12
    row = next(iter(stored(source_db, Source)))
    assert row.resume is None and row.cursor == cursor_at(NOW)
    assert len(stored(source_db, Item)) == 12
    ids = {(i.scheme, i.value) for i in stored(source_db, ItemId)}
    assert ("ietf", "draft-acme-w1") in ids
    assert ("url", "https://datatracker.ietf.org/doc/draft-acme-w1") in ids

    fake.requests.clear()
    later = NOW + timedelta(hours=12)
    again = await intake.run_source(
        source_db, fetcher, settings_in(tmp_path), "ietf_drafts", clock=lambda: later
    )
    assert again.outcome == "ok" and again.items_new == 0
    assert fake.seen[0][0] == (NOW - MARGIN).replace(microsecond=0)
    await fetcher.aclose()


async def test_a_new_revision_is_a_version_of_the_same_item(
    source_db: Database, tmp_path: Path
) -> None:
    rows = [draft(1, ago(hours=2), rev="00")]
    fake = FakeIetf(rows)
    fetcher = make_fetcher(fake, HOST)
    await intake.run_source(
        source_db, fetcher, settings_in(tmp_path), "ietf_drafts", clock=lambda: NOW
    )
    rows[0].update(rev="01", title="Draft 1 (revised)", time=NOW + timedelta(hours=1))
    run = await intake.run_source(
        source_db,
        fetcher,
        settings_in(tmp_path),
        "ietf_drafts",
        clock=lambda: NOW + timedelta(hours=12),
    )
    assert (run.outcome, run.items_new) == ("ok", 0)
    assert len(stored(source_db, Item)) == 1
    (version,) = [o for o in stored(source_db, Observation) if o.kind == "version"]
    assert version.value["version"] == "01" and version.value["title"] == "Draft 1 (revised)"
    await fetcher.aclose()


async def test_an_empty_answer_is_a_partial_run_and_the_cursor_stays(
    source_db: Database, tmp_path: Path
) -> None:
    kept = cursor_at(ago(hours=12))
    with source_db.write() as s:
        next(iter(s.scalars(select(Source)))).cursor = kept
    fetcher = make_fetcher(lambda r: httpx.Response(200, content=envelope([], 0)), HOST)
    run = await intake.run_source(
        source_db, fetcher, settings_in(tmp_path), "ietf_drafts", clock=lambda: NOW
    )
    assert (run.outcome, run.items_new, run.complete) == ("partial", 0, True)
    assert "the cursor stays" in (run.error or "")
    row = next(iter(stored(source_db, Source)))
    assert row.cursor == kept and row.resume is None
    await fetcher.aclose()


async def test_an_error_document_fails_the_run_and_keeps_the_cursor(
    source_db: Database, tmp_path: Path
) -> None:
    kept = cursor_at(ago(hours=12))
    with source_db.write() as s:
        next(iter(s.scalars(select(Source)))).cursor = kept
    fetcher = make_fetcher(lambda r: httpx.Response(200, content=b'{"error": "Bad"}'), HOST)
    with pytest.raises(SourceError):
        await intake.run_source(
            source_db, fetcher, settings_in(tmp_path), "ietf_drafts", clock=lambda: NOW
        )
    assert stored(source_db, SourceRun)[0].outcome == "failed"
    assert next(iter(stored(source_db, Source))).cursor == kept
    await fetcher.aclose()


async def test_a_run_cut_by_the_page_cap_goes_on_from_its_resume(
    source_db: Database, tmp_path: Path
) -> None:
    fake = FakeIetf(table(12), size=5)
    fetcher = make_fetcher(fake, HOST)
    with pytest.raises(RetryLater):
        await intake.run_source(
            source_db,
            fetcher,
            settings_in(tmp_path),
            "ietf_drafts",
            clock=lambda: NOW,
            max_pages=1,
        )
    row = next(iter(stored(source_db, Source)))
    assert row.resume is not None and row.resume["offset"] == 5 and row.cursor is None
    fake.requests.clear()
    run = await intake.run_source(
        source_db, fetcher, settings_in(tmp_path), "ietf_drafts", clock=lambda: NOW
    )
    assert run.outcome == "ok" and [o for _, o in fake.seen] == [5, 10]
    assert len(stored(source_db, Item)) == 12
    await fetcher.aclose()
