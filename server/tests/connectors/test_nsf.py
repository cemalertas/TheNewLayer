"""The NSF awards connector: one window of award dates, read by offset (the first is 0)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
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
from tnl.connectors import CONNECTORS
from tnl.connectors.base import SourceError
from tnl.connectors.nsf import NsfConnector, parse, parse_page
from tnl.db import Database
from tnl.db.models import Item, ItemId, Source, SourceRun
from tnl.fetch.client import BudgetExhaustedError, FetchError
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

HOST = "api.nsf.gov"
TODAY = NOW.date()  # 2026-12-01
YESTERDAY = TODAY - timedelta(days=1)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def mdy(value: date) -> str:
    return value.strftime("%m/%d/%Y")


def from_mdy(text: str) -> date:
    return datetime.strptime(text, "%m/%d/%Y").date()


def award(n: int, listed: date) -> dict[str, Any]:
    return {
        "id": str(2600000 + n),
        "title": f"Award {n}",
        "abstractText": f"Abstract of award {n}.",
        "date": mdy(listed),
        "startDate": mdy(listed + timedelta(days=30)),
        "fundProgramName": "SBIR Phase I",
        "awardeeName": "Acme Labs",
        "estimatedTotalAmt": "275000",
    }


@dataclass
class FakeNsf:
    """The API as a mock transport: ``awards`` lists the awards oldest first; a window selects by
    date and a page holds at most ``size`` of them, read from ``offset`` (the first is 0)."""

    awards: list[dict[str, Any]]
    size: int = 5
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def seen(self) -> list[tuple[date, date, int]]:
        return [
            (
                from_mdy(r.url.params["dateStart"]),
                from_mdy(r.url.params["dateEnd"]),
                int(r.url.params["offset"]),
            )
            for r in self.requests
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        first, last = from_mdy(params["dateStart"]), from_mdy(params["dateEnd"])
        offset, rpp = int(params["offset"]), int(params["rpp"])
        rows = [a for a in self.awards if first <= from_mdy(a["date"]) <= last]
        chosen = rows[offset : offset + min(self.size, rpp)]
        body = {
            "response": {
                "award": chosen,
                "metadata": {"offset": offset, "rpp": rpp, "totalCount": len(rows)},
            }
        }
        return httpx.Response(200, content=json.dumps(body).encode())


def busy(first: int, last: int, per_day: int = 3) -> FakeNsf:
    awards = []
    n = 0
    for offset in range(first, last + 1):
        for _ in range(per_day):
            n += 1
            awards.append(award(n, day(offset)))
    return FakeNsf(awards)


async def drained(handler: Any, **kwargs: Any) -> tuple[list[Page], BaseException | None]:
    return await drain("nsf_awards", HOST, handler, **kwargs)


async def pages(handler: Any, **kwargs: Any) -> list[Page]:
    return await pages_of("nsf_awards", HOST, handler, **kwargs)


def envelope(rows: list[Any], total: int) -> bytes:
    body = {"response": {"award": rows, "metadata": {"offset": 0, "rpp": 25, "totalCount": total}}}
    return json.dumps(body).encode()


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("nsf_page.json"))
    assert rejected == []
    assert [r.external_id for r in records] == ["2700344", "2638815"]
    first = records[0]
    assert first.kind == "award"
    assert first.ids == (("nsf_award", "2700344"),)
    assert first.url == "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2700344"
    assert first.title.startswith("Travel: NSF Student Travel Grant for 2027 ACM Technical")
    assert first.body.startswith("The proposed project will support participation")
    assert first.published_at == datetime(2026, 11, 29, tzinfo=UTC)
    assert [(o.kind, o.value, o.value_num, o.only_on_change) for o in first.observations] == [
        ("program", "CER-ComputingEducationResearch", None, True),
        ("amount", None, 12000.0, True),
    ]
    assert first.version is None and first.links == ()
    assert first.raw is not None and first.raw["id"] == "2700344"
    assert records[1].observations[1].value_num == 100000.0


def test_the_capture_serves_every_award_it_counts() -> None:
    page = parse_page(fixture("nsf_page.json"))  # offset 0 of 28 to 30 November
    assert (page.total, page.rows, page.empty_window) == (2, 2, False)
    # The same window at offset 2, past its end: an empty list under a count is not an empty window.
    tail = parse_page(fixture("nsf_empty_page.json"))
    assert (tail.total, tail.rows, tail.empty_window) == (2, 0, False)


def test_an_answer_that_counts_nothing_is_an_empty_window() -> None:
    for payload in (
        envelope([], 0),
        json.dumps({"response": {"metadata": {"totalCount": 0}}}).encode(),  # no award list
    ):
        page = parse_page(payload)
        assert (page.total, page.rows, page.empty_window) == (0, 0, True)


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = award(1, day(-1))
    row["title"] = "Follow-up of https://arxiv.org/abs/2502.00001"
    row["abstractText"] = "Extends arXiv:2501.01234v2, code at github.com/acme/widget."
    (record,), _ = parse(envelope([row], 1))
    wanted = ids_from_text(f"{record.title}\n{record.body}")
    assert len(wanted) == 3
    assert record.links == tuple(("mentions", scheme, value) for scheme, value in wanted)


def test_missing_envelope_raises_source_error() -> None:
    for payload in (
        b"<html>Service unavailable</html>",
        b"",
        b"null",
        b"[]",
        b"{}",
        b'{"response": []}',
        b'{"response": {}}',
        b'{"response": {"award": []}}',  # no metadata
        b'{"response": {"award": [], "metadata": {}}}',  # no count
        b'{"response": {"award": [], "metadata": {"totalCount": "many"}}}',
        b'{"response": {"award": [], "metadata": {"totalCount": true}}}',
        b'{"response": {"metadata": {"totalCount": 12}}}',  # a count with no award list
        b'{"response": {"award": {"id": "1"}, "metadata": {"totalCount": 1}}}',
        b'{"response": {"award": [{"id": "1", "title": "t"',  # cut off
    ):
        with pytest.raises(SourceError):
            parse(payload)


def test_error_document_raises_source_error() -> None:
    # An error text with HTTP 200 is never an empty page. The shape is assumed (a notification
    # list), as the capture holds no error answer; any answer without a count is refused too.
    note = {
        "serviceNotification": [
            {"notificationType": "ERROR", "notificationMessage": "dateStart is not a date"}
        ]
    }
    for document in (note, {"response": note}):
        with pytest.raises(SourceError, match="dateStart is not a date"):
            parse(json.dumps(document).encode())


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows = [award(n, day(-1)) for n in (1, 2, 3, 4, 5, 6)]
    del rows[1]["id"]
    rows[2]["title"] = "  "
    rows[3]["date"] = "last week"
    rows[4]["estimatedTotalAmt"] = "a lot"
    rows.append("not a row")  # type: ignore[arg-type]
    records, rejected = parse(envelope(rows, len(rows)))
    assert [r.external_id for r in records] == ["2600001", "2600006"]
    assert len(rejected) == 5
    assert rejected[0].raw["title"] == "Award 2"  # the whole row
    assert "id" in rejected[0].reason
    assert "title" in rejected[1].reason
    assert "date" in rejected[2].reason
    assert "amount" in rejected[3].reason
    assert rejected[4].raw == {"row": "not a row"}


def test_an_award_without_an_amount_has_no_amount_observation() -> None:
    row = award(1, day(-1))
    del row["estimatedTotalAmt"]
    row["fundProgramName"] = ""
    (record,), rejected = parse(envelope([row], 1))
    assert rejected == [] and record.observations == ()


# --- config and registry ---------------------------------------------------------------------


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = busy(-3, 0)
    for config in ({"first_lookback_days": 0}, {"first_lookback_days": "7"}):
        result, error = await drained(fake, config=config)
        assert isinstance(error, SourceError) and "config error" in str(error)
        assert result == [] and fake.requests == []


def test_the_registry_row_is_valid_and_registered() -> None:
    (entry,) = [e for e in load_registry() if e.connector == "nsf_awards"]
    assert entry.key == "nsf_awards" and entry.interval_s == 24 * 3600
    assert {"api.nsf.gov", "www.nsf.gov"} <= set(entry.hosts)
    assert entry.planned is None and entry.blocked is None
    assert isinstance(CONNECTORS["nsf_awards"], NsfConnector)
    assert NsfConnector().snapshot is False


# --- the request -----------------------------------------------------------------------------


async def test_request_carries_the_cursor_window() -> None:
    fake = busy(-12, 0)
    await pages(fake, cursor={"date": day(-3).isoformat()})
    # From the cursor's day minus seven to today.
    assert fake.seen[0] == (day(-10), TODAY, 0)
    assert {(a, b) for a, b, _ in fake.seen} == {(day(-10), TODAY)}
    request = fake.requests[0]
    assert request.method == "GET" and request.url.scheme == "https" and request.url.host == HOST
    assert request.url.path == "/services/v1/awards.json"
    params = request.url.params
    assert params["dateStart"] == mdy(day(-10)) and params["dateEnd"] == mdy(TODAY)
    assert params["rpp"] == "25"
    assert params["printFields"].split(",") == [
        "id", "title", "abstractText", "date", "startDate", "fundProgramName",
        "awardeeName", "estimatedTotalAmt",
    ]  # fmt: skip
    assert request.headers["user-agent"] == "tnl/0.1" and request.content == b""


async def test_first_run_looks_back_seven_days_and_the_config_can_change_it() -> None:
    fake = busy(-12, 0)
    await pages(fake)
    assert fake.seen[0][:2] == (day(-7), TODAY)
    fake = busy(-12, 0)
    await pages(fake, config={"first_lookback_days": 2})
    assert fake.seen[0][:2] == (day(-2), TODAY)


async def test_an_unreadable_cursor_is_a_first_run() -> None:
    for cursor in ({"date": "yesterday"}, {"date": 5}, {}, {"date": None}, {"date": "2026-13-45"}):
        fake = busy(-12, 0)
        await pages(fake, cursor=cursor)
        assert fake.seen[0][0] == day(-7), cursor


async def test_nsf_offset_starts_at_zero() -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 8)], size=3)
    await pages(fake)
    # The plan said 1; offset 1 skips the window's first award (capture, 2026-12-01).
    assert [o for _, _, o in fake.seen] == [0, 3, 6]  # the next is offset plus rows


# --- paging ----------------------------------------------------------------------------------


async def test_pages_until_exhausted() -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)  # 12 awards, 5 a page
    result = await pages(fake)
    assert [o for _, _, o in fake.seen] == [0, 5, 10]  # no request at 12
    assert [len(p.records) for p in result] == [5, 5, 2]
    assert {p.available for p in result} == {12}


async def test_a_list_that_ends_on_a_page_boundary_ends_the_window() -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 11)], size=5)
    result = await pages(fake)
    assert [o for _, _, o in fake.seen] == [0, 5]
    assert result[-1].resume is None


async def test_the_offset_rises_by_the_pages_record_count_not_by_the_page_size() -> None:
    # A server that serves 3 when asked for 25: the next offset follows what was read.
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 11)], size=3)
    await pages(fake)
    assert [o for _, _, o in fake.seen] == [0, 3, 6, 9]


async def test_nsf_cursor_is_yesterday_and_only_on_the_last_page() -> None:
    fake = busy(-9, 0, per_day=4)
    result = await pages(fake, cursor={"date": day(-2).isoformat()})
    assert len(result) > 2
    assert [p.cursor is None for p in result] == [True] * (len(result) - 1) + [False]
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_the_cursor_never_passes_yesterday_even_with_awards_dated_today() -> None:
    fake = FakeNsf([award(n, TODAY) for n in range(1, 4)])
    result = await pages(fake, cursor={"date": YESTERDAY.isoformat()})
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}
    fake = FakeNsf([award(1, day(-3)), *[award(n, day(5)) for n in range(2, 5)]])
    result = await pages(fake)
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_a_cursor_in_the_future_is_not_trusted_and_a_cursor_never_moves_back() -> None:
    fake = busy(-12, 0)
    result = await pages(fake, cursor={"date": day(5).isoformat()})
    assert fake.seen[0][:2] == (day(-8), TODAY)  # yesterday minus seven, not the future
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}
    # A resume whose window ended days ago closes days up to its own end; the cursor stays put.
    cursor = {"date": day(-2).isoformat()}
    resume = {
        "from": day(-12).isoformat(), "to": day(-6).isoformat(), "offset": 0, "total": None,
    }  # fmt: skip
    fake = busy(-12, 0)
    result = await pages(fake, cursor=cursor, resume=resume)
    assert result[-1].cursor == {"date": day(-2).isoformat()}


async def test_every_page_but_the_last_carries_resume_with_the_window_and_the_offset() -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)
    result = await pages(fake, cursor={"date": day(-1).isoformat()})
    window = {"from": day(-8).isoformat(), "to": TODAY.isoformat()}
    assert [p.resume is None for p in result] == [False, False, True]
    assert result[0].resume == {**window, "offset": 5, "total": 12}
    assert result[1].resume == {**window, "offset": 10, "total": 12}


async def test_resume_continues_where_the_last_page_stopped() -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)
    first = (await pages(fake))[:1]
    stopped_at = first[-1].resume
    assert stopped_at is not None and stopped_at["offset"] == 5
    fake.requests.clear()
    result = await pages(fake, resume=stopped_at)
    assert [o for _, _, o in fake.seen] == [5, 10]
    assert result[-1].resume is None and result[-1].cursor is not None


async def test_nsf_resume_continues_the_same_window_at_its_offset() -> None:
    # The run stopped on the 28th and goes on on the 30th: it reads the window it began with,
    # at the offset it had; the cursor then follows that window, not the new day.
    first, last = day(-4), day(-2)
    fake = FakeNsf([award(n, first) for n in range(1, 13)], size=5)
    resume = {"from": first.isoformat(), "to": last.isoformat(), "offset": 5, "total": 12}
    result = await pages(fake, cursor={"date": day(-6).isoformat()}, resume=resume)
    assert fake.seen == [(first, last, 5), (first, last, 10)]
    assert result[-1].cursor == {"date": (last - timedelta(days=1)).isoformat()}


async def test_a_resume_that_does_not_fit_is_ignored() -> None:
    cursor = {"date": day(-2).isoformat()}
    good: dict[str, Any] = {
        "from": day(-9).isoformat(), "to": TODAY.isoformat(), "offset": 5, "total": 12,
    }  # fmt: skip
    bad: list[dict[str, Any]] = [
        {},
        {**good, "from": "2026-11-xx"},
        {**good, "to": "soon"},
        {**good, "from": 5},
        {**good, "from": TODAY.isoformat(), "to": day(-2).isoformat()},  # begins after it ends
        {**good, "to": day(4).isoformat()},  # ends in the future
        {**good, "from": day(-400).isoformat()},  # a window no run makes
        {**good, "from": day(-20).isoformat(), "to": day(-10).isoformat()},  # long gone
        {**good, "offset": -1},  # offsets start at zero
        {**good, "offset": "5"},
        {**good, "offset": True},
        {**good, "total": None},  # an offset without the total it was read under
        {**good, "total": 0},
        {**good, "total": "12"},
        {**good, "offset": 12, "total": 12},  # nothing left to read in it
        {**good, "offset": 13},
    ]
    for resume in bad:
        fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)
        await pages(fake, cursor=cursor, resume=resume)
        assert fake.seen[0] == (day(-9), TODAY, 0), resume


async def test_the_total_of_the_latest_page_decides_where_the_window_ends() -> None:
    # Final review finding 2 replaced "the first page's total decides": records that arrive
    # during the read can push unread ones past it, so the window reads on to 16.
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 17)], size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(fake(request).content)
        body["response"]["metadata"]["totalCount"] = (
            12 if request.url.params["offset"] == "0" else 16
        )
        return httpx.Response(200, content=json.dumps(body).encode())

    result = await pages(answer)
    assert [len(p.records) for p in result] == [5, 5, 5, 1]  # offset 15 holds 1; 16 >= 16 ends it
    assert result[-1].resume is None and result[-1].cursor is not None


async def test_validators_use_the_cache_key_and_only_when_the_answer_has_some() -> None:
    plain = FakeNsf([award(1, YESTERDAY)])
    assert (await pages(plain))[0].validators == ()

    def with_etag(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=plain(request).content,
            headers={"ETag": '"abc"', "Last-Modified": "Mon, 30 Nov 2026 10:00:00 GMT"},
        )

    result = await pages(with_etag)
    (url, etag, modified) = result[0].validators[0]
    assert url.startswith("https://api.nsf.gov/services/v1/awards.json?")
    query = httpx.URL(url).params
    assert query["dateStart"] == mdy(day(-7)) and query["offset"] == "0"
    assert (etag, modified) == ('"abc"', "Mon, 30 Nov 2026 10:00:00 GMT")


# --- an answer that does not hold the records it counted ----------------------------------------


async def test_an_empty_page_under_the_total_raises_source_error_after_the_pages_before_it() -> (
    None
):
    # The strict rule (the capture's one off-by-one was the offset, not the count).
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)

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

    result, error = await drained(answer, cursor={"date": day(-3).isoformat()})
    assert isinstance(error, SourceError) and "empty page at offset 0" in str(error)
    assert "40" in str(error)
    assert result == []


async def test_nothing_in_a_window_of_several_days_is_a_warning_without_a_cursor() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope([], 0))

    for cursor, days in (
        (None, 8),  # a first run: seven days back and today
        ({"date": day(-2).isoformat()}, 10),  # the overlap makes every later window long
        ({"date": day(-30).isoformat()}, 38),
    ):
        result = await pages(answer, cursor=cursor)
        (page,) = result
        assert page.cursor is None and page.resume is None and list(page.records) == []
        assert len(page.warnings) == 1 and f"{days} days" in page.warnings[0]
        assert "nsf" in page.warnings[0] and TODAY.isoformat() in page.warnings[0]
        assert page.available == 0


async def test_nothing_in_a_window_of_two_days_is_an_empty_window() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope([], 0))

    resume = {"from": YESTERDAY.isoformat(), "to": TODAY.isoformat(), "offset": 0, "total": None}
    result = await pages(answer, cursor={"date": day(-3).isoformat()}, resume=resume)
    (page,) = result
    assert page.warnings == () and page.available == 0 and page.resume is None
    assert page.cursor == {"date": YESTERDAY.isoformat()}


async def test_error_document_with_http_200_fails_the_run_and_moves_nothing() -> None:
    note = {"serviceNotification": [{"notificationType": "ERROR", "notificationMessage": "Bad"}]}

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(note).encode())

    result, error = await drained(answer, cursor={"date": day(-3).isoformat()})
    assert isinstance(error, SourceError) and "Bad" in str(error)
    assert "offset 0" in str(error) and result == []


async def test_a_failure_on_a_later_page_hands_over_the_earlier_pages_and_the_resume() -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "10":
            return httpx.Response(500)
        return fake(request)

    result, error = await drained(answer)
    assert isinstance(error, FetchError) and not isinstance(error, BudgetExhaustedError)
    assert len(result) == 2 and all(p.cursor is None for p in result)
    assert result[-1].resume is not None and result[-1].resume["offset"] == 10


async def test_budget_exhausted_passes_through_with_its_delay() -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)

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
                key="nsf_awards",
                name="NSF awards",
                role="technology",
                connector="nsf_awards",
                config={},
                state="active",
                interval_s=24 * 3600,
                created_at=NOW,
                hosts=["api.nsf.gov", "www.nsf.gov"],
            )
        )
    return db


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows = list(s.scalars(select(model)))
        s.expunge_all()
        return rows


async def test_a_run_stores_every_award_and_the_next_run_stores_nothing_again(
    source_db: Database, tmp_path: Path
) -> None:
    fake = busy(-3, 0)  # 12 awards over four days; 5 a page
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(source_db, fetcher, settings, "nsf_awards", clock=lambda: NOW)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 3, 12)
    row = next(iter(stored(source_db, Source)))
    assert row.resume is None and row.cursor == {"date": YESTERDAY.isoformat()}
    assert len(stored(source_db, Item)) == 12
    urls = {i.value for i in stored(source_db, ItemId) if i.scheme == "url"}
    assert "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2600001" in urls

    fake.requests.clear()
    again = await intake.run_source(source_db, fetcher, settings, "nsf_awards", clock=lambda: NOW)
    assert again.outcome == "ok" and again.items_new == 0
    assert fake.seen[0][:2] == (day(-8), TODAY)  # yesterday minus the overlap
    assert len(stored(source_db, Item)) == 12
    await fetcher.aclose()


async def test_an_empty_page_under_the_total_fails_the_run_and_the_resume_stays(
    source_db: Database, tmp_path: Path
) -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 4)])

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "0":
            body = json.loads(fake(request).content)
            body["response"]["award"] = body["response"]["award"][:2]
            body["response"]["metadata"]["totalCount"] = 3
            return httpx.Response(200, content=json.dumps(body).encode())
        return httpx.Response(200, content=envelope([], 3))

    fetcher = make_fetcher(answer, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(SourceError, match="empty page at offset 2"):
        await intake.run_source(source_db, fetcher, settings, "nsf_awards", clock=lambda: NOW)
    run = stored(source_db, SourceRun)[0]
    assert (run.outcome, run.items_new) == ("failed", 2)  # the page before it is kept
    row = next(iter(stored(source_db, Source)))
    assert row.cursor is None and row.resume is not None and row.resume["offset"] == 2
    await fetcher.aclose()


async def test_an_error_document_fails_the_run_and_keeps_the_cursor(
    source_db: Database, tmp_path: Path
) -> None:
    kept = {"date": day(-3).isoformat()}
    with source_db.write() as s:
        next(iter(s.scalars(select(Source)))).cursor = kept
    note = {"serviceNotification": [{"notificationType": "ERROR", "notificationMessage": "Bad"}]}
    fetcher = make_fetcher(lambda r: httpx.Response(200, content=json.dumps(note).encode()), HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(SourceError):
        await intake.run_source(source_db, fetcher, settings, "nsf_awards", clock=lambda: NOW)
    assert stored(source_db, SourceRun)[0].outcome == "failed"
    assert next(iter(stored(source_db, Source))).cursor == kept
    await fetcher.aclose()


async def test_a_run_cut_by_the_page_cap_goes_on_from_its_resume(
    source_db: Database, tmp_path: Path
) -> None:
    fake = FakeNsf([award(n, YESTERDAY) for n in range(1, 13)], size=5)
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater):
        await intake.run_source(
            source_db, fetcher, settings, "nsf_awards", clock=lambda: NOW, max_pages=1
        )
    row = next(iter(stored(source_db, Source)))
    assert row.resume is not None and row.resume["offset"] == 5 and row.cursor is None
    fake.requests.clear()
    run = await intake.run_source(source_db, fetcher, settings, "nsf_awards", clock=lambda: NOW)
    assert run.outcome == "ok" and [o for _, _, o in fake.seen] == [5, 10]
    assert len(stored(source_db, Item)) == 12
    await fetcher.aclose()
