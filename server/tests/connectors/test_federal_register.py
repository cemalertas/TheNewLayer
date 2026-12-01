"""The Federal Register connector: rules and proposed rules of a window of dates, by page."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tests.connectors.support import drain, fixture, make_fetcher, pages_of
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS, federal_register
from tnl.connectors.base import SourceError
from tnl.connectors.federal_register import FederalRegisterConnector, parse, parse_page
from tnl.db import Database
from tnl.db.models import DemandEvidence, Item, Observation, RejectedRecord, Source
from tnl.fetch.client import BudgetExhaustedError, FetchError
from tnl.ids import ids_from_text, ids_from_url
from tnl.ingest import Page
from tnl.registry import load_registry

HOST = "www.federalregister.gov"
TODAY = NOW.date()  # 2026-12-01, a Tuesday
YESTERDAY = TODAY - timedelta(days=1)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def document(n: int, published: date, *, kind: str = "Rule", **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "title": f"Document {n}",
        "type": kind,
        "abstract": f"Abstract of document {n}.",
        "document_number": f"2026-{20000 + n}",
        "html_url": (
            f"https://www.federalregister.gov/documents/{published:%Y/%m/%d}/"
            f"2026-{20000 + n}/document-{n}"
        ),
        "publication_date": published.isoformat(),
        "effective_on": None,
        "comments_close_on": None,
        "agencies": [{"name": "Agency A", "id": 1}],
    }
    row.update(extra)
    return row


class FakeFr:
    """``documents.json``: the window's documents oldest first, ``per_page`` a page, with
    ``count``, ``total_pages`` and ``next_page_url``; an empty window has only a ``count``."""

    def __init__(
        self,
        documents: list[dict[str, Any]],
        *,
        size: int | None = None,
        past_end: str = "empty",
        extra: dict[int, dict[str, Any]] | None = None,
    ) -> None:
        self.documents = documents
        self.size = size  # the page size the server applies, whatever is asked
        self.past_end = past_end  # "empty": results []; "bare": no results key at all
        self.extra = extra or {}
        self.requests: list[httpx.Request] = []

    @property
    def seen(self) -> list[tuple[date, date, int]]:
        out = []
        for request in self.requests:
            p = request.url.params
            out.append(
                (
                    date.fromisoformat(p["conditions[publication_date][gte]"]),
                    date.fromisoformat(p["conditions[publication_date][lte]"]),
                    int(p["page"]),
                )
            )
        return out

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        p = request.url.params
        first = date.fromisoformat(p["conditions[publication_date][gte]"])
        last = date.fromisoformat(p["conditions[publication_date][lte]"])
        page, per_page = int(p["page"]), min(int(p["per_page"]), self.size or 1000)
        rows = [
            d for d in self.documents if first <= date.fromisoformat(d["publication_date"]) <= last
        ]
        answer: dict[str, Any] = {"description": "Documents", "count": len(rows)}
        if rows:
            total_pages = -(-len(rows) // per_page)
            answer["total_pages"] = total_pages
            chunk = rows[(page - 1) * per_page : page * per_page]
            if chunk or self.past_end == "empty":
                answer["results"] = chunk
            if page < total_pages:
                answer["next_page_url"] = f"https://{HOST}/api/v1/documents?page={page + 1}"
        answer.update(self.extra.get(len(self.requests), {}))
        return httpx.Response(200, json=answer)


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(federal_register, "PAGE_SIZE", 5)


async def drained(handler: Any, **kwargs: Any) -> tuple[list[Page], BaseException | None]:
    return await drain("federal_register", HOST, handler, **kwargs)


async def pages(handler: Any, **kwargs: Any) -> list[Page]:
    return await pages_of("federal_register", HOST, handler, **kwargs)


def ids_of(page: Page) -> list[str]:
    return [r.external_id for r in page.records]


def envelope(rows: list[Any], count: int | None = None, **extra: Any) -> bytes:
    return json.dumps(
        {"count": len(rows) if count is None else count, "total_pages": 1, "results": rows, **extra}
    ).encode()


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("fr_page.json"))
    assert rejected == []
    assert [r.external_id for r in records] == ["2026-24209", "2026-24213", "2026-24214"]
    first = records[0]
    assert first.kind == "rule"
    assert first.ids == (("fr", "2026-24209"),)
    assert first.url == (
        "https://www.federalregister.gov/documents/2026/11/30/2026-24209/"
        "data-reporting-requirements-for-certain-event-contracts"
    )
    assert first.title == "Data Reporting Requirements for Certain Event Contracts"
    assert first.body.startswith("The Commodity Futures Trading Commission")
    assert first.published_at == datetime(2026, 11, 30, tzinfo=UTC)
    assert [(o.kind, o.value, o.value_num, o.only_on_change) for o in first.observations] == [
        ("effective_on", "2027-01-29", None, True),
        ("agencies", ["Commodity Futures Trading Commission"], None, True),
    ]  # comments_close_on is null in the capture: no observation
    assert records[1].observations[1].value == [
        "Health and Human Services Department",
        "Food and Drug Administration",
    ]
    mentions = tuple(
        ("mentions", scheme, value)
        for scheme, value in ids_from_text(f"{first.title}\n{first.body}")
    )
    assert first.links == mentions
    assert first.raw is not None and first.raw["document_number"] == "2026-24209"
    # The id is what a pasted address finds.
    assert ("fr", "2026-24209") in ids_from_url(first.url)


def test_the_envelope_gives_the_count_and_the_row_count() -> None:
    page = parse_page(fixture("fr_page.json"))
    assert (page.count, page.rows, page.has_next) == (22, 3, True)
    empty = parse_page(fixture("fr_empty.json"))  # as captured: a count and nothing else
    assert (empty.count, empty.rows, empty.has_next) == (0, 0, False)


def test_fr_dates_become_observations() -> None:
    row = document(
        1, day(-1), kind="Proposed Rule", effective_on=None, comments_close_on="2027-01-15"
    )
    ((record,), _) = parse(envelope([row]))
    assert record.kind == "proposed_rule"
    assert [(o.kind, o.value, o.only_on_change) for o in record.observations] == [
        ("comments_close_on", "2027-01-15", True),
        ("agencies", ["Agency A"], True),
    ]
    row = document(2, day(-1), effective_on="2027-02-01", comments_close_on="2027-01-15")
    ((record,), _) = parse(envelope([row]))
    assert [(o.kind, o.value) for o in record.observations] == [
        ("effective_on", "2027-02-01"),
        ("comments_close_on", "2027-01-15"),
        ("agencies", ["Agency A"]),
    ]


def test_fr_rule_has_no_evidence_row() -> None:
    records, _ = parse(fixture("fr_page.json"))
    assert records and all(r.evidence is None for r in records)


def test_a_document_without_an_abstract_or_agencies_is_kept() -> None:
    row = document(1, day(-1), abstract=None, agencies=[])
    ((record,), rejected) = parse(envelope([row]))
    assert rejected == [] and record.body == "" and record.observations == ()


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = document(
        1, day(-1), title="Rule on arXiv:2501.01234v2", abstract="See github.com/acme/widget."
    )
    ((record,), _) = parse(envelope([row]))
    wanted = ids_from_text(f"{record.title}\n{record.body}")
    assert len(wanted) == 2
    assert record.links == tuple(("mentions", scheme, value) for scheme, value in wanted)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"<html>Service unavailable</html>",
        b"null",
        b"[]",
        b"{}",
        b'{"results": []}',  # no count
        b'{"count": "many", "results": []}',
        b'{"count": true, "results": []}',
        b'{"count": -1, "results": []}',
        b'{"count": 1, "results": {"title": "t"}}',  # results is not a list
        b'{"count": 1, "results": [{"title": "t"',  # cut off
    ],
)
def test_missing_envelope_raises_source_error(payload: bytes) -> None:
    with pytest.raises(SourceError):
        parse(payload)


def test_error_document_raises_source_error() -> None:
    with pytest.raises(SourceError, match="Invalid publication date"):
        parse(
            json.dumps({"status": 400, "errors": {"publication_date": "Invalid publication date"}})
        )
    with pytest.raises(SourceError, match="Bad request"):
        parse(json.dumps({"message": "Bad request"}))


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows: list[Any] = [document(n, day(-1)) for n in (1, 2, 3, 4, 5, 6)]
    del rows[1]["document_number"]
    rows[2]["type"] = "Notice"
    rows[3]["publication_date"] = "last week"
    rows[4]["title"] = " "
    rows.append("not a row")
    records, rejected = parse(envelope(rows))
    assert [r.external_id for r in records] == ["2026-20001", "2026-20006"]
    assert len(rejected) == 5
    assert rejected[0].raw["title"] == "Document 2"  # the whole row
    assert "document_number" in rejected[0].reason
    assert "Notice" in rejected[1].reason
    assert "publication_date" in rejected[2].reason
    assert "title" in rejected[3].reason
    assert rejected[4].raw == {"row": "not a row"}


# --- config and registry ---------------------------------------------------------------------


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = FakeFr([])
    for config in ({"first_lookback_days": 0}, {"first_lookback_days": "7"}):
        result, error = await drained(fake, config=config)
        assert isinstance(error, SourceError) and "config error" in str(error)
        assert result == [] and fake.requests == []


def test_the_registry_row_is_valid_and_registered() -> None:
    (entry,) = [e for e in load_registry() if e.connector == "federal_register"]
    assert entry.key == "federal_register" and entry.interval_s == 24 * 3600
    assert entry.role == "problem" and "www.federalregister.gov" in entry.hosts
    assert entry.planned is None and entry.blocked is None
    assert isinstance(CONNECTORS["federal_register"], FederalRegisterConnector)


# --- the request -----------------------------------------------------------------------------


async def test_request_carries_the_cursor() -> None:
    fake = FakeFr([document(1, day(-1))])
    await pages(fake, cursor={"date": day(-3).isoformat()})
    (request,) = fake.requests
    assert request.url.host == HOST and request.url.path == "/api/v1/documents.json"
    p = request.url.params
    assert p.get_list("conditions[type][]") == ["RULE", "PRORULE"]
    assert p["conditions[publication_date][gte]"] == day(-3).isoformat()  # the cursor's day
    assert p["conditions[publication_date][lte]"] == TODAY.isoformat()  # the window ends today
    assert (p["order"], p["per_page"], p["page"]) == ("oldest", "100", "1")
    assert p.get_list("fields[]") == [
        "title",
        "type",
        "abstract",
        "document_number",
        "html_url",
        "publication_date",
        "effective_on",
        "comments_close_on",
        "agencies",
    ]
    assert request.headers["user-agent"] == "tnl/0.1"


async def test_first_run_looks_back_seven_days_and_the_config_can_change_it() -> None:
    fake = FakeFr([document(1, day(-1))])
    await pages(fake)
    assert fake.seen == [(day(-7), TODAY, 1)]
    fake = FakeFr([document(1, day(-1))])
    await pages(fake, config={"first_lookback_days": 2})
    assert fake.seen == [(day(-2), TODAY, 1)]


async def test_an_unreadable_cursor_is_a_first_run() -> None:
    for cursor in ({"date": "yesterday"}, {"date": 5}, {}, {"date": None}, {"date": "2026-13-45"}):
        fake = FakeFr([document(1, day(-1))])
        await pages(fake, cursor=cursor)
        assert fake.seen[0][0] == day(-7), cursor


async def test_a_cursor_from_the_future_is_not_trusted() -> None:
    fake = FakeFr([document(1, TODAY)])
    await pages(fake, cursor={"date": day(30).isoformat()})
    assert fake.seen == [(YESTERDAY, TODAY, 1)]


# --- paging ----------------------------------------------------------------------------------


async def test_pages_follow_next_page_url_until_it_is_gone(small_pages: None) -> None:
    fake = FakeFr([document(n, YESTERDAY) for n in range(1, 13)])  # 12 documents, 5 a page
    result = await pages(fake)
    assert [p for _, _, p in fake.seen] == [1, 2, 3]
    assert [len(p.records) for p in result] == [5, 5, 2]
    assert {p.available for p in result} == {12}


async def test_the_cursor_is_yesterday_and_only_on_the_last_page(small_pages: None) -> None:
    fake = FakeFr([document(n, day(-3)) for n in range(1, 13)])
    result = await pages(fake, cursor={"date": day(-4).isoformat()})
    assert [p.cursor is None for p in result] == [True, True, False]
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_every_page_but_the_last_carries_the_window_and_the_next_page(
    small_pages: None,
) -> None:
    fake = FakeFr([document(n, YESTERDAY) for n in range(1, 13)])
    result = await pages(fake, cursor={"date": day(-4).isoformat()})
    assert [p.resume for p in result] == [
        {"from": day(-4).isoformat(), "page": 2, "read": 5},
        {"from": day(-4).isoformat(), "page": 3, "read": 10},
        None,
    ]


async def test_a_full_page_never_ends_the_read(small_pages: None) -> None:
    # 10 documents, 5 a page, and the server says nothing more follows page 2: the next page is
    # asked for all the same, and only an empty answer ends the window.
    fake = FakeFr([document(n, YESTERDAY) for n in range(1, 11)])
    result = await pages(fake)
    assert [p for _, _, p in fake.seen] == [1, 2, 3]
    assert [len(p.records) for p in result] == [5, 5, 0]
    assert result[-1].resume is None and result[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_an_empty_page_without_results_key_after_a_full_page_ends_the_window(
    small_pages: None,
) -> None:
    fake = FakeFr([document(n, YESTERDAY) for n in range(1, 6)], past_end="bare")
    result = await pages(fake)
    assert [len(p.records) for p in result] == [5, 0] and result[-1].resume is None


async def test_a_page_that_promises_more_and_lists_none_is_a_failure(small_pages: None) -> None:
    rows = [document(n, YESTERDAY) for n in range(1, 13)]
    fake = FakeFr(rows, extra={2: {"results": []}})
    result, error = await drained(fake)
    assert isinstance(error, SourceError) and "empty page" in str(error)
    # page one was yielded first, with its resume; then a page that clears the resume
    assert [len(p.records) for p in result] == [5, 0]
    assert result[0].resume == {"from": day(-7).isoformat(), "page": 2, "read": 5}
    assert result[1].resume is None and all(p.cursor is None for p in result)


async def test_a_later_page_that_counts_nothing_is_a_failure_not_the_end(small_pages: None) -> None:
    # A wrong answer of "no documents" must not end a window that has pages read already.
    rows = [document(n, YESTERDAY) for n in range(1, 13)]
    fake = FakeFr(rows, extra={2: {"count": 0, "results": [], "next_page_url": ""}})
    result, error = await drained(fake)
    assert isinstance(error, SourceError) and "empty page 2" in str(error)
    assert [len(p.records) for p in result] == [5, 0] and result[0].resume is not None
    assert result[1].resume is None and all(p.cursor is None for p in result)


async def test_a_short_last_page_that_leaves_the_count_unmet_moves_no_cursor() -> None:
    # Final review finding 3: one row, a count of ten and no next link. The window is not read
    # to its end: the page is kept, the cursor stays, and the next run reads the window again.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope([document(1, YESTERDAY)], count=10))

    result, error = await drained(handler, cursor={"date": day(-3).isoformat()})
    assert isinstance(error, SourceError) and "1 of 10" in str(error)
    assert [len(p.records) for p in result] == [1]
    assert result[0].cursor is None and result[0].resume is None


async def test_an_empty_page_ends_the_read_only_when_the_rows_read_meet_the_count(
    small_pages: None,
) -> None:
    # Page one is short (3 rows) but says more follow; page two is empty under a count of 5:
    # 3 rows were read, not 5, so the empty page is a failure, not the end.
    rows = [document(n, YESTERDAY) for n in range(1, 4)]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["page"] == "1":
            return httpx.Response(
                200, content=envelope(rows, count=5, next_page_url=f"https://{HOST}/x?page=2")
            )
        return httpx.Response(200, content=envelope([], count=5))

    result, error = await drained(handler)
    assert isinstance(error, SourceError) and "empty page 2" in str(error)
    assert all(p.cursor is None for p in result)


async def test_a_resumed_window_checks_the_count_with_the_rows_it_read() -> None:
    # Re-review, finding 3: after a resume the pages before were taken as full, so four of ten
    # documents were accepted; the same four in one run were refused.
    def handler(request: httpx.Request) -> httpx.Response:
        page = request.url.params["page"]
        rows = [document(n, YESTERDAY) for n in ((1, 2) if page == "1" else (3, 4))]
        more = {"next_page_url": f"https://{HOST}/x?page=2"} if page == "1" else {}
        return httpx.Response(200, content=envelope(rows, count=10, **more))

    cursor = {"date": day(-3).isoformat()}
    whole, error = await drained(handler, cursor=cursor)
    assert isinstance(error, SourceError) and "4 of 10" in str(error)
    assert whole[0].resume == {"from": day(-3).isoformat(), "page": 2, "read": 2}
    resumed, error = await drained(handler, cursor=cursor, resume=whole[0].resume)
    assert isinstance(error, SourceError) and "4 of 10" in str(error)
    assert all(p.cursor is None for p in resumed)


async def test_a_resume_that_meets_a_repaginated_listing_clears_itself() -> None:
    # Final review: {page 2, read 2} against an upstream that now serves all four rows on page 1
    # and an empty page 2 stalled for good. The run fails, clears the resume and moves no cursor.
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["page"] == "1":
            return httpx.Response(
                200, content=envelope([document(n, YESTERDAY) for n in (1, 2, 3, 4)], count=4)
            )
        return httpx.Response(200, content=envelope([], count=4))

    cursor = {"date": day(-3).isoformat()}
    resume = {"from": day(-3).isoformat(), "page": 2, "read": 2}
    stuck, error = await drained(handler, cursor=cursor, resume=resume)
    assert isinstance(error, SourceError) and "empty page 2" in str(error)
    assert len(stuck) == 1
    assert list(stuck[0].records) == [] and stuck[0].cursor is None and stuck[0].resume is None
    again = await pages(handler, cursor=cursor, resume=stuck[-1].resume)
    assert [len(p.records) for p in again] == [4] and again[-1].resume is None
    assert again[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_a_server_that_applies_a_smaller_page_size_is_followed(small_pages: None) -> None:
    fake = FakeFr([document(n, YESTERDAY) for n in range(1, 8)], size=3)
    result = await pages(fake)
    assert [len(p.records) for p in result] == [3, 3, 1]


async def test_the_first_page_that_counts_records_and_lists_none_is_a_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"count": 40, "total_pages": 1, "docs": []})

    result, error = await drained(handler)
    assert isinstance(error, SourceError) and "count" in str(error) and result == []


async def test_the_page_cap_is_a_failure_not_a_loop(
    small_pages: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(federal_register, "MAX_PAGES", 3)

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [document(n, YESTERDAY) for n in range(1, 6)]
        return httpx.Response(200, json={"count": 99, "results": rows, "next_page_url": "x"})

    result, error = await drained(handler)
    assert isinstance(error, SourceError) and "more than 3 pages" in str(error)
    assert [len(p.records) for p in result] == [5, 5, 5]


async def test_the_cursor_never_passes_yesterday_even_with_documents_published_today() -> None:
    fake = FakeFr([document(n, TODAY) for n in range(1, 4)])
    result = await pages(fake, cursor={"date": YESTERDAY.isoformat()})
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}
    assert len(result[-1].records) == 3  # today's documents are stored; the day is read again


async def test_a_window_that_begins_today_leaves_the_cursor_alone() -> None:
    fake = FakeFr([document(1, TODAY)])
    result = await pages(fake, config={"first_lookback_days": 0.5})
    assert fake.seen == [(TODAY, TODAY, 1)]
    assert result[-1].cursor is None and len(result[-1].records) == 1


# --- an empty window -------------------------------------------------------------------------


async def test_a_weekend_with_nothing_published_moves_the_cursor_to_yesterday() -> None:
    monday = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    fake = FakeFr([document(1, date(2026, 11, 27))])  # published on Friday only
    result = await pages(fake, cursor={"date": "2026-11-28"}, now=monday)  # Saturday
    (page,) = result
    assert not page.records and page.warnings == ()
    assert page.cursor == {"date": "2026-11-29"}  # Sunday: Saturday and Sunday are closed
    assert page.available == 0


async def test_an_empty_window_over_a_weekday_is_a_warning_and_the_cursor_stays() -> None:
    fake = FakeFr([])
    result = await pages(fake, cursor={"date": day(-4).isoformat()})
    (page,) = result
    assert page.cursor is None and not page.records
    assert "no documents" in page.warnings[0] and "cursor stays" in page.warnings[0]


async def test_an_empty_first_run_is_a_warning_too() -> None:
    result = await pages(FakeFr([]))
    assert result[0].cursor is None and result[0].warnings


async def test_a_closed_weekend_day_and_today_with_nothing_is_believed() -> None:
    fake = FakeFr([])
    monday = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    result = await pages(fake, cursor={"date": "2026-11-29"}, now=monday)  # Sunday
    assert result[0].cursor == {"date": "2026-11-29"} and result[0].warnings == ()


# --- resume ----------------------------------------------------------------------------------


async def test_fr_resume_continues_the_same_window_at_its_page(small_pages: None) -> None:
    fake = FakeFr([document(n, day(-3)) for n in range(1, 13)])
    full = await pages(fake, cursor={"date": day(-5).isoformat()})
    second = full[1]
    assert second.resume == {"from": day(-5).isoformat(), "page": 3, "read": 10}
    # The run stopped after page two; the cursor is still older than the window it was in.
    fake2 = FakeFr([document(n, day(-3)) for n in range(1, 13)])
    rest = await pages(fake2, cursor={"date": day(-9).isoformat()}, resume=full[0].resume)
    assert fake2.seen == [(day(-5), TODAY, 2), (day(-5), TODAY, 3)]
    assert rest[-1].resume is None and rest[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_a_resume_from_a_day_ago_goes_on_with_a_window_that_ends_today(
    small_pages: None,
) -> None:
    fake = FakeFr([document(n, YESTERDAY) for n in range(1, 8)])
    await pages(fake, resume={"from": day(-2).isoformat(), "page": 2, "read": 5})
    assert fake.seen[0] == (day(-2), TODAY, 2)


@pytest.mark.parametrize(
    "resume",
    [
        {"from": day(-2).isoformat(), "page": 2},  # no read: the count could not be checked
        {"from": day(-2).isoformat(), "page": 2, "read": -1},
        {"from": day(-2).isoformat(), "page": 2, "read": "5"},
        {"from": "soon", "page": 2, "read": 5},
        {"from": day(1).isoformat(), "page": 2, "read": 5},
        {"from": day(-400).isoformat(), "page": 2, "read": 5},
        {"from": day(-2).isoformat(), "page": 0, "read": 5},
        {"from": day(-2).isoformat(), "page": True, "read": 5},
        {"from": day(-2).isoformat(), "page": "2", "read": 5},
        {"from": day(-2).isoformat(), "page": 100000, "read": 5},
        {"from": day(-2).isoformat()},
        {"page": 2},
        "page 2",
    ],
)
async def test_a_resume_that_does_not_fit_is_ignored(resume: Any) -> None:
    fake = FakeFr([document(1, YESTERDAY)])
    await pages(fake, cursor={"date": day(-3).isoformat()}, resume=resume)
    assert fake.seen == [(day(-3), TODAY, 1)]


# --- failures --------------------------------------------------------------------------------


async def test_a_page_that_fails_after_the_first_leaves_the_pages_before_it(
    small_pages: None,
) -> None:
    class Dies(FakeFr):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if len(self.requests) == 1:
                self.requests.append(request)
                return httpx.Response(503)
            return super().__call__(request)

    fake = Dies([document(n, YESTERDAY) for n in range(1, 13)])
    result, error = await drained(fake)
    assert isinstance(error, FetchError) and not isinstance(error, BudgetExhaustedError)
    assert [len(p.records) for p in result] == [5]  # yielded before the error; no cursor
    assert result[0].cursor is None and result[0].resume is not None


async def test_budget_exhausted_passes_through_after_the_page_in_hand(small_pages: None) -> None:
    class Limited(FakeFr):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if len(self.requests) >= 1:
                self.requests.append(request)
                return httpx.Response(429, headers={"Retry-After": "600"})
            return super().__call__(request)

    fake = Limited([document(n, YESTERDAY) for n in range(1, 13)])
    result, error = await drained(fake)
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 600
    assert [len(p.records) for p in result] == [5]


# --- end to end through run_source -----------------------------------------------------------


def add_source(db: Database) -> None:
    with db.write() as s:
        s.add(
            Source(
                key="federal_register",
                name="Federal Register",
                role="problem",
                connector="federal_register",
                config={},
                state="active",
                interval_s=24 * 3600,
                created_at=NOW,
                hosts=["www.federalregister.gov"],
            )
        )


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows_ = list(s.scalars(select(model)))
        s.expunge_all()
        return rows_


async def test_a_run_stores_every_document_and_a_second_run_stores_nothing_again(
    db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db)
    rows = [document(n, day(-(n % 3) - 1), effective_on="2027-01-01") for n in range(1, 13)]
    rows.sort(key=lambda r: r["publication_date"])
    fake = FakeFr(rows)
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "federal_register", clock=lambda: NOW)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 3, 12)
    row = stored(db, Source)[0]
    assert row.resume is None and row.cursor == {"date": YESTERDAY.isoformat()}
    assert stored(db, DemandEvidence) == []  # a rule is a trigger, not a statement of need
    kinds = {o.kind for o in stored(db, Observation)}
    assert {"effective_on", "agencies"} <= kinds
    again = await intake.run_source(db, fetcher, settings, "federal_register", clock=lambda: NOW)
    assert (again.outcome, again.items_new) == ("ok", 0)
    assert len(stored(db, Item)) == 12
    assert len([o for o in stored(db, Observation) if o.kind == "effective_on"]) == 12  # no copy
    await fetcher.aclose()


async def test_a_document_that_cannot_be_read_is_kept_whole_and_shown(
    db: Database, tmp_path: Path
) -> None:
    add_source(db)
    bad = document(2, YESTERDAY)
    del bad["html_url"]
    fake = FakeFr([document(1, YESTERDAY), bad])
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "federal_register", clock=lambda: NOW)
    assert (run.outcome, run.rejected, run.items_new) == ("partial", 1, 1)
    (kept,) = stored(db, RejectedRecord)
    assert "html_url" in kept.reason
    await fetcher.aclose()
