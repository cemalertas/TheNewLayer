"""The NIH RePORTER connector: one window of dates added, POSTed and read by offset."""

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
from tnl.connectors.nih import NihConnector, parse, parse_page
from tnl.db import Database
from tnl.db.models import Item, ItemId, Source, SourceRun
from tnl.fetch.client import BudgetExhaustedError, FetchError
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

HOST = "api.reporter.nih.gov"
TODAY = NOW.date()  # 2026-12-01
YESTERDAY = TODAY - timedelta(days=1)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def project(n: int, added: date, *, activity: str = "R01") -> dict[str, Any]:
    return {
        "appl_id": 11000000 + n,
        "project_title": f"Project {n}",
        "abstract_text": f"Abstract of project {n}.",
        "date_added": f"{added.isoformat()}T17:03:58",
        "activity_code": activity,
        "award_amount": 250000 + n,
        "project_detail_url": f"https://reporter.nih.gov/project-details/{11000000 + n}",
    }


@dataclass
class FakeNih:
    """The API as a mock transport: ``projects`` lists the projects oldest first; a window
    selects by the day of ``date_added`` and a page holds at most ``size`` of them."""

    projects: list[dict[str, Any]]
    size: int = 5
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]

    @property
    def seen(self) -> list[tuple[date, date, int]]:
        out = []
        for body in self.bodies:
            window = body["criteria"]["date_added"]
            out.append(
                (
                    date.fromisoformat(window["from_date"]),
                    date.fromisoformat(window["to_date"]),
                    body["offset"],
                )
            )
        return out

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.method == "POST"
        body = json.loads(request.content)
        window = body["criteria"]["date_added"]
        first, last = date.fromisoformat(window["from_date"]), date.fromisoformat(window["to_date"])
        rows = [
            p for p in self.projects if first <= date.fromisoformat(p["date_added"][:10]) <= last
        ]
        offset, limit = body["offset"], body["limit"]
        chosen = rows[offset : offset + min(self.size, limit)]
        answer = {
            "meta": {"search_id": "x", "total": len(rows), "offset": offset, "limit": limit},
            "results": chosen,
        }
        return httpx.Response(200, content=json.dumps(answer).encode())


def busy(first: int, last: int, per_day: int = 3) -> FakeNih:
    projects = []
    n = 0
    for offset in range(first, last + 1):
        for _ in range(per_day):
            n += 1
            projects.append(project(n, day(offset)))
    return FakeNih(projects)


async def drained(handler: Any, **kwargs: Any) -> tuple[list[Page], BaseException | None]:
    return await drain("nih_reporter", HOST, handler, **kwargs)


async def pages(handler: Any, **kwargs: Any) -> list[Page]:
    return await pages_of("nih_reporter", HOST, handler, **kwargs)


def envelope(rows: list[Any], total: int) -> bytes:
    return json.dumps(
        {"meta": {"total": total, "offset": 0, "limit": 500}, "results": rows}
    ).encode()


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("nih_page.json"))
    assert rejected == []
    assert [r.external_id for r in records] == ["11491605", "11526140", "11640240"]
    first = records[0]
    assert first.kind == "award"
    assert first.ids == (("nih_appl", "11491605"),)
    assert first.url == "https://reporter.nih.gov/project-details/11491605"
    assert first.raw is not None and first.raw["project_detail_url"] == first.url  # as captured
    assert first.title.startswith("Runx1 and alveolar-like mTECs control thymic central")
    assert first.body.startswith("Project Summary\nThe immune system relies")
    assert first.published_at == datetime(2026, 11, 28, 17, 3, 58, tzinfo=UTC)
    assert [(o.kind, o.value, o.value_num, o.only_on_change) for o in first.observations] == [
        ("activity_code", "R01", None, True),
        ("amount", None, 670842.0, True),
    ]
    assert first.version is None and first.links == ()
    assert first.raw is not None and first.raw["appl_id"] == 11491605


def test_the_envelope_gives_the_total_and_the_row_count() -> None:
    page = parse_page(fixture("nih_page.json"))
    assert (page.total, page.rows, page.empty_window) == (114, 3, False)


def test_nih_activity_code_is_kept() -> None:
    # R43 and R44 are the SBIR codes (Task 25 needs them); R42 is in the capture.
    codes = {r.external_id: r.observations[0].value for r in parse(fixture("nih_page.json"))[0]}
    assert codes == {"11491605": "R01", "11526140": "R01", "11640240": "R42"}
    rows = [project(1, day(-1), activity="R43"), project(2, day(-1), activity="R44")]
    records, rejected = parse(envelope(rows, 2))
    assert rejected == []
    assert [(o.kind, o.value) for r in records for o in r.observations if o.kind != "amount"] == [
        ("activity_code", "R43"),
        ("activity_code", "R44"),
    ]


def test_an_answer_that_counts_nothing_is_an_empty_window() -> None:
    page = parse_page(envelope([], 0))
    assert (page.total, page.rows, page.empty_window) == (0, 0, True)


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = project(1, day(-1))
    row["project_title"] = "Follow-up of https://arxiv.org/abs/2502.00001"
    row["abstract_text"] = "Extends arXiv:2501.01234v2, code at github.com/acme/widget."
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
        b'{"results": []}',  # no meta
        b'{"meta": [], "results": []}',
        b'{"meta": {}, "results": []}',  # no total
        b'{"meta": {"total": "many"}, "results": []}',
        b'{"meta": {"total": true}, "results": []}',
        b'{"meta": {"total": -1}, "results": []}',
        b'{"meta": {"total": 5}}',  # no results
        b'{"meta": {"total": 1}, "results": {"appl_id": 1}}',
        b'{"meta": {"total": 1}, "results": [{"appl_id": 1, "project_title": "t"',  # cut off
    ):
        with pytest.raises(SourceError):
            parse(payload)


def test_error_document_raises_source_error() -> None:
    # An error text with HTTP 200 is never an empty page. The shape is assumed, as the capture
    # holds no error answer: any answer without meta and results is refused, and its message
    # is kept when it has one.
    with pytest.raises(SourceError, match="Invalid date range"):
        parse(json.dumps({"status": 400, "message": "Invalid date range"}).encode())
    with pytest.raises(SourceError, match="Bad criteria"):
        parse(json.dumps({"error": "Bad criteria"}).encode())


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows = [project(n, day(-1)) for n in (1, 2, 3, 4, 5, 6)]
    del rows[1]["appl_id"]
    rows[2]["project_title"] = None
    rows[3]["date_added"] = "last week"
    rows[4]["award_amount"] = "a lot"
    rows.append("not a row")  # type: ignore[arg-type]
    records, rejected = parse(envelope(rows, len(rows)))
    assert [r.external_id for r in records] == ["11000001", "11000006"]
    assert len(rejected) == 5
    assert rejected[0].raw["project_title"] == "Project 2"  # the whole row
    assert "appl_id" in rejected[0].reason
    assert "title" in rejected[1].reason
    assert "date_added" in rejected[2].reason
    assert "amount" in rejected[3].reason
    assert rejected[4].raw == {"row": "not a row"}


def test_a_project_without_an_abstract_or_an_amount_is_kept() -> None:
    row = project(1, day(-1))
    row["abstract_text"] = None
    row["award_amount"] = None
    (record,), rejected = parse(envelope([row], 1))
    assert rejected == [] and record.body == ""
    assert [o.kind for o in record.observations] == ["activity_code"]


# --- config and registry ---------------------------------------------------------------------


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = busy(-3, 0)
    for config in ({"first_lookback_days": 0}, {"first_lookback_days": "7"}):
        result, error = await drained(fake, config=config)
        assert isinstance(error, SourceError) and "config error" in str(error)
        assert result == [] and fake.requests == []


def test_the_registry_row_is_valid_and_registered() -> None:
    (entry,) = [e for e in load_registry() if e.connector == "nih_reporter"]
    assert entry.key == "nih_reporter" and entry.interval_s == 24 * 3600
    assert {"api.reporter.nih.gov", "reporter.nih.gov"} <= set(entry.hosts)
    assert entry.planned is None and entry.blocked is None
    assert isinstance(CONNECTORS["nih_reporter"], NihConnector)
    assert NihConnector().snapshot is False


# --- the request -----------------------------------------------------------------------------


async def test_request_carries_the_cursor_window() -> None:
    fake = busy(-12, 0)
    await pages(fake, cursor={"date": day(-3).isoformat()})
    assert fake.seen[0] == (day(-10), TODAY, 0)  # the cursor's day minus seven, to today
    assert {(a, b) for a, b, _ in fake.seen} == {(day(-10), TODAY)}
    request = fake.requests[0]
    assert request.method == "POST" and request.url == f"https://{HOST}/v2/projects/search"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["user-agent"] == "tnl/0.1"
    assert json.loads(request.content) == {
        "criteria": {
            "date_added": {"from_date": day(-10).isoformat(), "to_date": TODAY.isoformat()}
        },
        "offset": 0,
        "limit": 500,
        "sort_field": "date_added",
        "sort_order": "asc",
    }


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


# --- paging ----------------------------------------------------------------------------------


async def test_pages_until_exhausted() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)  # 12, 5 a page
    result = await pages(fake)
    assert [o for _, _, o in fake.seen] == [0, 5, 10]  # no request at 12
    assert [len(p.records) for p in result] == [5, 5, 2]
    assert {p.available for p in result} == {12}  # meta.total, for every page


async def test_a_list_that_ends_on_a_page_boundary_ends_the_window() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 11)], size=5)
    result = await pages(fake)
    assert [o for _, _, o in fake.seen] == [0, 5]
    assert result[-1].resume is None


async def test_the_offset_rises_by_the_pages_record_count_not_by_the_limit() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 11)], size=3)
    await pages(fake)
    assert [o for _, _, o in fake.seen] == [0, 3, 6, 9]
    assert {b["limit"] for b in fake.bodies} == {500}


async def test_nih_cursor_is_yesterday_and_only_on_the_last_page() -> None:
    fake = busy(-9, 0, per_day=4)
    result = await pages(fake, cursor={"date": day(-2).isoformat()})
    assert len(result) > 2
    assert [p.cursor is None for p in result] == [True] * (len(result) - 1) + [False]
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_the_cursor_never_passes_yesterday_even_with_projects_added_today() -> None:
    fake = FakeNih([project(n, TODAY) for n in range(1, 4)])
    result = await pages(fake, cursor={"date": YESTERDAY.isoformat()})
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}
    fake = FakeNih([project(1, day(-3)), *[project(n, day(5)) for n in range(2, 5)]])
    result = await pages(fake)
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_a_cursor_in_the_future_is_not_trusted_and_a_cursor_never_moves_back() -> None:
    fake = busy(-12, 0)
    result = await pages(fake, cursor={"date": day(5).isoformat()})
    assert fake.seen[0][:2] == (day(-8), TODAY)  # yesterday minus seven, not the future
    assert result[-1].cursor == {"date": YESTERDAY.isoformat()}
    cursor = {"date": day(-2).isoformat()}
    resume = {
        "from": day(-12).isoformat(), "to": day(-6).isoformat(), "offset": 0, "total": None,
    }  # fmt: skip
    fake = busy(-12, 0)
    result = await pages(fake, cursor=cursor, resume=resume)
    assert result[-1].cursor == {"date": day(-2).isoformat()}


async def test_every_page_but_the_last_carries_resume_with_the_window_and_the_offset() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)
    result = await pages(fake, cursor={"date": day(-1).isoformat()})
    window = {"from": day(-8).isoformat(), "to": TODAY.isoformat()}
    assert [p.resume is None for p in result] == [False, False, True]
    assert result[0].resume == {**window, "offset": 5, "total": 12}
    assert result[1].resume == {**window, "offset": 10, "total": 12}


async def test_resume_continues_where_the_last_page_stopped() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)
    first = (await pages(fake))[:1]
    stopped_at = first[-1].resume
    assert stopped_at is not None and stopped_at["offset"] == 5
    fake.requests.clear()
    result = await pages(fake, resume=stopped_at)
    assert [o for _, _, o in fake.seen] == [5, 10]
    assert result[-1].resume is None and result[-1].cursor is not None


async def test_nih_resume_continues_the_same_window_at_its_offset() -> None:
    # The run stopped on the 28th and goes on on the 30th: it reads the window it began with,
    # at the offset it had; the cursor then follows that window, not the new day.
    first, last = day(-4), day(-2)
    fake = FakeNih([project(n, first) for n in range(1, 13)], size=5)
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
        {**good, "offset": -1},
        {**good, "offset": "5"},
        {**good, "offset": True},
        {**good, "total": None},  # an offset without the total it was read under
        {**good, "total": 0},
        {**good, "total": "12"},
        {**good, "offset": 12, "total": 12},  # nothing left to read in it
        {**good, "offset": 13},
    ]
    for resume in bad:
        fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)
        await pages(fake, cursor=cursor, resume=resume)
        assert fake.seen[0] == (day(-9), TODAY, 0), resume


async def test_the_total_of_the_latest_page_decides_where_the_window_ends() -> None:
    # Final review finding 2 replaced "the first page's total decides": records that arrive
    # during the read can push unread ones past it, so the window reads on to 16.
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 17)], size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(fake(request).content)
        body["meta"]["total"] = 12 if json.loads(request.content)["offset"] == 0 else 16
        return httpx.Response(200, content=json.dumps(body).encode())

    result = await pages(answer)
    assert [len(p.records) for p in result] == [5, 5, 5, 1]  # offset 15 holds 1; 16 >= 16 ends it
    assert result[-1].resume is None and result[-1].cursor is not None


async def test_a_page_that_says_a_lower_total_does_not_end_the_window() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(fake(request).content)
        if json.loads(request.content)["offset"] == 5:
            body["meta"]["total"] = 6  # a wrong, low total
        return httpx.Response(200, content=json.dumps(body).encode())

    result = await pages(answer)
    assert [o for _, _, o in fake.seen] == [0, 5, 10]
    assert len(result) == 3 and result[1].cursor is None


async def test_validators_use_the_cache_key_and_only_when_the_answer_has_some() -> None:
    plain = FakeNih([project(1, YESTERDAY)])
    assert (await pages(plain))[0].validators == ()

    def with_etag(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=plain(request).content,
            headers={"ETag": '"abc"', "Last-Modified": "Mon, 30 Nov 2026 10:00:00 GMT"},
        )

    result = await pages(with_etag)
    (url, etag, modified) = result[0].validators[0]
    assert url == f"https://{HOST}/v2/projects/search"
    assert (etag, modified) == ('"abc"', "Mon, 30 Nov 2026 10:00:00 GMT")


# --- an answer that does not hold the records it counted ----------------------------------------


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
        assert "nih" in page.warnings[0] and TODAY.isoformat() in page.warnings[0]
        assert page.available == 0


async def test_nothing_in_a_window_of_two_days_is_an_empty_window() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope([], 0))

    resume = {"from": YESTERDAY.isoformat(), "to": TODAY.isoformat(), "offset": 0, "total": None}
    result = await pages(answer, cursor={"date": day(-3).isoformat()}, resume=resume)
    (page,) = result
    assert page.warnings == () and page.available == 0 and page.resume is None
    assert page.cursor == {"date": YESTERDAY.isoformat()}


async def test_an_empty_page_under_the_total_raises_source_error_after_the_pages_before_it() -> (
    None
):
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["offset"] == 5:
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
    assert result == []


async def test_a_total_that_is_below_the_first_pages_rows_fails() -> None:
    rows = [project(n, YESTERDAY) for n in range(1, 4)]

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=envelope(rows, 2))

    result, error = await drained(answer)
    assert isinstance(error, SourceError) and "total 2" in str(error) and result == []


async def test_error_document_with_http_200_fails_the_run_and_moves_nothing() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"status": 400, "message": "Invalid date range"}')

    result, error = await drained(answer, cursor={"date": day(-3).isoformat()})
    assert isinstance(error, SourceError) and "Invalid date range" in str(error)
    assert "offset 0" in str(error) and result == []


async def test_a_failure_on_a_later_page_hands_over_the_earlier_pages_and_the_resume() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["offset"] == 10:
            return httpx.Response(500)
        return fake(request)

    result, error = await drained(answer)
    assert isinstance(error, FetchError) and not isinstance(error, BudgetExhaustedError)
    assert len(result) == 2 and all(p.cursor is None for p in result)
    assert result[-1].resume is not None and result[-1].resume["offset"] == 10


async def test_budget_exhausted_passes_through_with_its_delay() -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)

    def answer(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["offset"] == 5:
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
                key="nih_reporter",
                name="NIH RePORTER",
                role="technology",
                connector="nih_reporter",
                config={},
                state="active",
                interval_s=24 * 3600,
                created_at=NOW,
                hosts=["api.reporter.nih.gov", "reporter.nih.gov"],
            )
        )
    return db


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows = list(s.scalars(select(model)))
        s.expunge_all()
        return rows


async def test_a_run_stores_every_project_and_the_next_run_stores_nothing_again(
    source_db: Database, tmp_path: Path
) -> None:
    fake = busy(-3, 0)  # 12 projects over four days; 5 a page
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(source_db, fetcher, settings, "nih_reporter", clock=lambda: NOW)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 3, 12)
    assert run.available == 12
    row = next(iter(stored(source_db, Source)))
    assert row.resume is None and row.cursor == {"date": YESTERDAY.isoformat()}
    assert len(stored(source_db, Item)) == 12
    ids = {(i.scheme, i.value) for i in stored(source_db, ItemId)}
    assert ("nih_appl", "11000001") in ids
    assert ("url", "https://reporter.nih.gov/project-details/11000001") in ids

    fake.requests.clear()
    again = await intake.run_source(source_db, fetcher, settings, "nih_reporter", clock=lambda: NOW)
    assert again.outcome == "ok" and again.items_new == 0
    assert fake.seen[0][:2] == (day(-8), TODAY)  # yesterday minus the overlap
    assert len(stored(source_db, Item)) == 12
    await fetcher.aclose()


async def test_an_error_document_fails_the_run_and_keeps_the_cursor(
    source_db: Database, tmp_path: Path
) -> None:
    kept = {"date": day(-3).isoformat()}
    with source_db.write() as s:
        next(iter(s.scalars(select(Source)))).cursor = kept
    fetcher = make_fetcher(lambda r: httpx.Response(200, content=b'{"message": "Bad"}'), HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(SourceError):
        await intake.run_source(source_db, fetcher, settings, "nih_reporter", clock=lambda: NOW)
    assert stored(source_db, SourceRun)[0].outcome == "failed"
    assert next(iter(stored(source_db, Source))).cursor == kept
    await fetcher.aclose()


async def test_a_run_cut_by_the_page_cap_goes_on_from_its_resume(
    source_db: Database, tmp_path: Path
) -> None:
    fake = FakeNih([project(n, YESTERDAY) for n in range(1, 13)], size=5)
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater):
        await intake.run_source(
            source_db, fetcher, settings, "nih_reporter", clock=lambda: NOW, max_pages=1
        )
    row = next(iter(stored(source_db, Source)))
    assert row.resume is not None and row.resume["offset"] == 5 and row.cursor is None
    fake.requests.clear()
    run = await intake.run_source(source_db, fetcher, settings, "nih_reporter", clock=lambda: NOW)
    assert run.outcome == "ok" and [o for _, _, o in fake.seen] == [5, 10]
    assert len(stored(source_db, Item)) == 12
    await fetcher.aclose()
