"""The Hugging Face daily papers connector: one dated listing per day, read oldest first."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS, hf_papers
from tnl.connectors.base import SourceError
from tnl.connectors.hf_papers import HfDailyPapersConnector, parse
from tnl.db import Database
from tnl.db.models import Item, ItemId, Observation, Source, SourceRun
from tnl.fetch.client import BudgetExhaustedError, Fetcher, FetchError, HostPolicy
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = NOW.date()  # 2026-12-01, a Tuesday
YESTERDAY = TODAY - timedelta(days=1)
LISTING = "https://huggingface.co/api/daily_papers"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def day(offset: int) -> date:
    """The date ``offset`` days from today (negative: in the past)."""
    return TODAY + timedelta(days=offset)


def row_of(paper_id: str, listed: date, upvotes: int | None = 5) -> dict[str, Any]:
    stamp = f"{listed.isoformat()}T00:00:00.000Z"
    paper: dict[str, Any] = {
        "id": paper_id,
        "title": f"Paper {paper_id}",
        "summary": f"Summary of {paper_id}.",
        "publishedAt": f"{(listed - timedelta(days=2)).isoformat()}T00:00:00.000Z",
        "submittedOnDailyAt": stamp,
        "authors": [{"name": "A. Author", "hidden": False}],
    }
    if upvotes is not None:
        paper["upvotes"] = upvotes
    return {
        "paper": paper,
        "publishedAt": f"{listed.isoformat()}T00:00:00.000Z",
        "title": f"Paper {paper_id}",
        "summary": f"Summary of {paper_id}.",
    }


@dataclass
class FakeHf:
    """The listing as a mock transport: ``papers`` maps an ISO date to the rows it lists.

    An answer holds the rows ``[p * limit, (p + 1) * limit)`` of the day; ``clamp`` makes the API
    answer with fewer rows than the ``limit`` asked for (an unknown maximum).
    """

    papers: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    broken: dict[str, int] = field(default_factory=dict)  # date -> HTTP status
    broken_at: dict[tuple[str, int], int] = field(default_factory=dict)  # (date, p) -> status
    clamp: int | None = None
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def calls(self) -> list[tuple[str, int]]:
        return [(r.url.params["date"], int(r.url.params["p"])) for r in self.requests]

    @property
    def dates(self) -> list[str]:
        """The dates requested, each once, in order."""
        return list(dict.fromkeys(date_ for date_, _ in self.calls))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        wanted, page = request.url.params["date"], int(request.url.params["p"])
        if wanted in self.broken:
            return httpx.Response(self.broken[wanted])
        if (wanted, page) in self.broken_at:
            return httpx.Response(self.broken_at[(wanted, page)])
        limit = int(request.url.params["limit"])
        if self.clamp is not None:
            limit = min(limit, self.clamp)
        rows = self.papers.get(wanted, [])[page * limit : (page + 1) * limit]
        return httpx.Response(200, content=json.dumps(rows).encode())


def busy_days(first: int, last: int) -> FakeHf:
    """A listing with two papers on every day from day(first) to day(last)."""
    papers: dict[str, list[dict[str, Any]]] = {}
    for n in range(first, last + 1):
        listed = day(n)
        papers[listed.isoformat()] = [
            row_of(f"2611.{listed.toordinal() % 1000:03d}{k:02d}", listed) for k in range(2)
        ]
    return FakeHf(papers)


def make_fetcher(handler: Callable[[httpx.Request], httpx.Response]) -> Fetcher:
    async def no_sleep(_: float) -> None:
        return None

    return Fetcher(
        transport=httpx.MockTransport(handler),
        policies={"huggingface.co": HostPolicy(0.0)},
        retries=0,
        sleep=no_sleep,
    )


async def drain(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    cursor: dict[str, Any] | None = None,
    resume: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    now: datetime = NOW,
) -> tuple[list[Page], BaseException | None]:
    """Every page the connector yields, and the exception that ended it (or None)."""
    fetcher = make_fetcher(handler)
    pages: list[Page] = []
    try:
        async for page in HfDailyPapersConnector().pages(
            config=config or {},
            cursor=cursor,
            resume=resume,
            fetcher=fetcher,
            now=now,
            settings=Settings(data_dir=Path(".")),
        ):
            pages.append(page)
    except Exception as exc:
        return pages, exc
    finally:
        await fetcher.aclose()
    return pages, None


async def pages_of(handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any) -> list[Page]:
    pages, error = await drain(handler, **kwargs)
    assert error is None, error
    return pages


def cursor_dates(pages: list[Page]) -> list[str]:
    return [p.cursor["date"] for p in pages if p.cursor is not None]


# --- parsing ---------------------------------------------------------------------------------


def test_parse_hf_fixture() -> None:
    records, rejected = parse(fixture("hf_daily.json"))
    assert rejected == []
    assert [r.external_id for r in records] == ["2611.34051", "2611.34232", "2611.34813"]
    first = records[0]
    assert first.kind == "preprint"
    assert first.url == "https://huggingface.co/papers/2611.34051"
    assert (
        first.title
        == "Stable Gated DeltaNet-2: Understanding and Mitigating Recurrent State Instability"
    )
    assert first.body.startswith("Linear attention offers an efficient solution")
    assert first.authors[:3] == ("Xichong Zhang", "Xixuan Hao", "Zhichen Liu")
    assert len(first.authors) == 14
    # The paper's own date (paper.publishedAt), not the day of the listing (publishedAt).
    assert first.published_at == datetime(2026, 11, 25, 0, 0, tzinfo=UTC)
    assert first.ids == (("arxiv", "2611.34051"),)
    assert [(o.kind, o.value_num, o.only_on_change) for o in first.observations] == [
        ("upvotes", 146.0, True)
    ]
    assert first.version is None
    assert first.links == ()
    assert first.raw is not None and first.raw["paper"]["id"] == "2611.34051"
    assert [r.observations[0].value_num for r in records] == [146.0, 123.0, 73.0]


def test_the_undated_listing_parses_the_same_way() -> None:
    records, rejected = parse(fixture("hf_daily_undated.json"))
    assert rejected == [] and len(records) == 3
    assert all(r.url.startswith("https://huggingface.co/papers/") for r in records)


def test_the_capture_shows_that_the_date_parameter_is_honoured() -> None:
    # Step of Task 9: the dated and the undated capture list different days. The dated one is
    # the day asked for; the undated one is the newest day. So the source is dated, not a snapshot.
    def listed_days(name: str) -> set[str]:
        rows = json.loads(fixture(name))
        return {r["paper"]["submittedOnDailyAt"][:10] for r in rows}

    assert listed_days("hf_daily.json") == {"2026-11-27"}
    assert listed_days("hf_daily_undated.json") == {"2026-11-30"}


def test_missing_envelope_raises_source_error() -> None:
    for payload in (
        b'{"error": "Internal Server Error"}',
        b'{"papers": []}',
        b"<html>maintenance</html>",
        b"",
        b"null",
        b'"a string"',
        b'[{"paper": {"id": "2611.00001", "title": "cut off',
    ):
        with pytest.raises(SourceError):
            parse(payload)


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows = json.loads(fixture("hf_daily.json"))
    del rows[1]["paper"]["id"]
    rows.append("not a row")
    rows.append({"paper": {"id": "2611.99999", "title": "No dates", "summary": "x"}})
    records, rejected = parse(json.dumps(rows).encode())
    assert [r.external_id for r in records] == ["2611.34051", "2611.34813"]
    assert len(rejected) == 3
    assert rejected[0].raw["paper"]["title"].startswith("OS-Omni")  # the whole row
    assert "id" in rejected[0].reason
    assert rejected[1].raw == {"row": "not a row"}
    assert "published" in rejected[2].reason


def test_an_empty_list_is_a_valid_answer() -> None:
    assert parse(b"[]") == ([], [])


def test_a_paper_without_upvotes_has_no_observation_and_ids_are_mentioned() -> None:
    row = row_of("2611.12345", day(-1), upvotes=None)
    row["paper"]["summary"] = "Extends arXiv:2501.01234v2, code at github.com/acme/widget."
    row["paper"]["title"] = "See https://arxiv.org/abs/2502.00001"
    (record,), rejected = parse(json.dumps([row]).encode())
    assert rejected == [] and record.observations == ()
    wanted = ids_from_text(f"{record.title}\n{record.body}")
    assert len(wanted) == 3
    assert record.links == tuple(("mentions", scheme, value) for scheme, value in wanted)


def test_the_listing_date_is_the_fallback_for_a_paper_without_its_own_date() -> None:
    row = row_of("2611.12345", day(-1))
    del row["paper"]["publishedAt"]
    (record,), _ = parse(json.dumps([row]).encode())
    assert record.published_at == datetime.combine(day(-1), datetime.min.time(), tzinfo=UTC)


# --- the request -----------------------------------------------------------------------------


def test_the_registry_row_is_valid_and_registered() -> None:
    entry = next(e for e in load_registry() if e.key == "hf_daily_papers")
    assert entry.connector == "hf_daily_papers" and entry.interval_s == 6 * 3600
    assert entry.hosts == ("huggingface.co",)
    assert "snapshot" not in entry.note
    assert isinstance(CONNECTORS["hf_daily_papers"], HfDailyPapersConnector)


def test_hf_is_a_dated_source_with_a_cursor_not_a_snapshot() -> None:
    # The capture shows that `date` is honoured, so snapshot mode is not used.
    assert HfDailyPapersConnector().snapshot is False


async def test_the_request_names_one_date_a_full_page_and_the_page_index() -> None:
    fake = FakeHf()
    await pages_of(fake, cursor={"date": YESTERDAY.isoformat()})
    request = fake.requests[0]
    assert request.url.scheme == "https" and request.url.host == "huggingface.co"
    assert request.url.path == "/api/daily_papers"
    assert dict(request.url.params) == {"date": day(-4).isoformat(), "limit": "100", "p": "0"}
    assert request.headers["user-agent"] == "tnl/0.1"
    assert all("if-none-match" not in r.headers for r in fake.requests)


# --- paging ----------------------------------------------------------------------------------


async def test_first_run_looks_back_seven_days_oldest_first() -> None:
    fake = busy_days(-9, 0)
    pages = await pages_of(fake)
    assert fake.dates == [day(n).isoformat() for n in range(-7, 1)]
    assert [len(p.records) for p in pages if p.records] == [2] * 8
    # Every day is read to its empty answer: p=0 holds the papers, p=1 is empty.
    assert fake.calls[:4] == [
        (day(-7).isoformat(), 0),
        (day(-7).isoformat(), 1),
        (day(-6).isoformat(), 0),
        (day(-6).isoformat(), 1),
    ]


async def test_first_lookback_days_comes_from_the_config() -> None:
    fake = busy_days(-9, 0)
    await pages_of(fake, config={"first_lookback_days": 2})
    assert fake.dates == [day(n).isoformat() for n in range(-2, 1)]


async def test_hf_rereads_three_days_before_its_cursor() -> None:
    fake = busy_days(-9, 0)
    cursor = {"date": day(-1).isoformat()}
    await pages_of(fake, cursor=cursor)
    assert fake.dates == [day(n).isoformat() for n in range(-4, 1)]  # cursor - 3 ... today


async def test_a_cursor_older_than_a_week_pages_every_day_in_between() -> None:
    fake = busy_days(-30, 0)
    await pages_of(fake, cursor={"date": day(-20).isoformat()})
    assert fake.dates == [day(n).isoformat() for n in range(-23, 1)]


async def test_hf_cursor_never_passes_yesterday() -> None:
    fake = busy_days(-9, 0)
    pages = await pages_of(fake, cursor={"date": day(-5).isoformat()})
    dates = cursor_dates(pages)
    assert dates and max(dates) == YESTERDAY.isoformat()
    # The page of today carries yesterday at most, and no page carries a date still filling.
    assert pages[-1].cursor == {"date": YESTERDAY.isoformat()}
    assert all(date.fromisoformat(d) <= YESTERDAY for d in dates)


async def test_the_cursor_does_not_move_back_while_the_reread_days_are_read() -> None:
    fake = busy_days(-9, 0)
    pages = await pages_of(fake, cursor={"date": day(-1).isoformat()})
    # Days -4 to -2 are read again, but the cursor stays where it was: yesterday.
    assert cursor_dates(pages) == [YESTERDAY.isoformat()] * 5  # one per day, on its empty answer


async def test_a_day_enters_the_cursor_only_with_its_empty_answer() -> None:
    fake = busy_days(-9, 0)
    pages = await pages_of(fake)
    assert cursor_dates(pages) == [day(n).isoformat() for n in range(-7, 0)] + [
        YESTERDAY.isoformat()
    ]
    # The page with a day's papers carries no cursor; the empty answer after them does.
    assert [p.cursor is None for p in pages] == [True, False] * 8


async def test_a_cursor_in_the_future_is_not_trusted_past_yesterday() -> None:
    fake = busy_days(-9, 0)
    pages = await pages_of(fake, cursor={"date": day(5).isoformat()})
    assert all(date.fromisoformat(d) <= YESTERDAY for d in cursor_dates(pages))


async def test_an_unreadable_cursor_is_a_first_run() -> None:
    for cursor in ({"date": "yesterday"}, {"date": 5}, {}, {"date": None}, {"other": "2026-11-29"}):
        fake = busy_days(-9, 0)
        await pages_of(fake, cursor=cursor)
        assert fake.dates[0] == day(-7).isoformat(), cursor


async def test_every_page_but_the_last_carries_resume() -> None:
    pages = await pages_of(busy_days(-9, 0), cursor={"date": day(-1).isoformat()})
    assert [p.resume is None for p in pages] == [False] * 9 + [True]
    end = TODAY.isoformat()
    # The papers of a day are followed by a request for its next page; its empty answer, by
    # the first page of the next day.
    assert pages[0].resume == {"date": day(-4).isoformat(), "end": end, "p": 1}
    assert pages[1].resume == {"date": day(-3).isoformat(), "end": end, "p": 0}
    assert pages[8].resume == {"date": TODAY.isoformat(), "end": end, "p": 1}


async def test_hf_last_page_clears_resume() -> None:
    pages = await pages_of(busy_days(-9, 0))
    assert pages[-1].resume is None and all(p.resume is not None for p in pages[:-1])
    # The last page of the run is the empty answer of today, never a page with papers.
    assert not list(pages[-1].records)
    # Also when the window is one day, and when the day's page is empty.
    one = await pages_of(FakeHf(), cursor={"date": day(-1).isoformat()}, config={})
    assert one[-1].resume is None
    single = await pages_of(FakeHf(), config={"first_lookback_days": 1})
    assert [p.resume is None for p in single] == [False, True]


async def test_resume_continues_where_the_last_page_stopped() -> None:
    fake = busy_days(-9, 0)
    first = (await pages_of(fake, cursor={"date": day(-1).isoformat()}))[:3]
    stopped_at = first[-1].resume
    assert stopped_at == {"date": day(-3).isoformat(), "end": TODAY.isoformat(), "p": 1}
    fake.requests.clear()
    await pages_of(fake, cursor={"date": day(-1).isoformat()}, resume=stopped_at)
    assert fake.calls[0] == (day(-3).isoformat(), 1)  # the page after the one read, not p=0
    assert fake.dates == [day(n).isoformat() for n in range(-3, 1)]


async def test_a_resume_in_the_middle_of_a_day_continues_at_its_page() -> None:
    day_ = YESTERDAY.isoformat()
    papers = {day_: [row_of(f"2611.{n:05d}", YESTERDAY) for n in range(120)]}
    resume = {"date": day_, "end": TODAY.isoformat(), "p": 1}
    fake = FakeHf(papers)
    pages = await pages_of(fake, cursor={"date": day(-2).isoformat()}, resume=resume)
    assert fake.calls == [(day_, 1), (day_, 2), (TODAY.isoformat(), 0)]
    assert [len(p.records) for p in pages] == [20, 0, 0]  # p=1 holds the last 20 of 120
    assert pages[0].cursor is None and pages[1].cursor == {"date": day_}


async def test_a_resume_keeps_the_window_it_started_with() -> None:
    # A run that stopped goes on to the end it was given, not to today: the cursor then follows
    # the days read, and the next run reads the days after it.
    fake = busy_days(-9, 0)
    resume = {"date": day(-3).isoformat(), "end": day(-1).isoformat(), "p": 0}
    pages = await pages_of(fake, cursor={"date": day(-5).isoformat()}, resume=resume)
    assert fake.dates == [day(-3).isoformat(), day(-2).isoformat(), day(-1).isoformat()]
    assert pages[-1].resume is None
    assert cursor_dates(pages) == [d.isoformat() for d in (day(-3), day(-2), day(-1))]


async def test_a_resume_that_does_not_fit_is_ignored() -> None:
    cursor = {"date": day(-1).isoformat()}
    end = TODAY.isoformat()
    begin = day(-2).isoformat()
    bad: list[dict[str, Any]] = [
        {},
        {"date": begin, "p": 0},  # no end
        {"date": begin, "end": end},  # no page index
        {"date": "2026-11-xx", "end": end, "p": 0},
        {"date": begin, "end": "soon", "p": 0},
        {"date": begin, "end": 5, "p": 0},
        {"date": 5, "end": end, "p": 0},
        {"date": begin, "end": day(3).isoformat(), "p": 0},  # an end in the future
        {"date": day(-1).isoformat(), "end": day(-3).isoformat(), "p": 0},  # begins after it ends
        {"date": day(-400).isoformat(), "end": end, "p": 0},  # a window no run makes
        {"date": day(-12).isoformat(), "end": day(-10).isoformat(), "p": 0},  # long gone
        {"date": None, "end": None, "p": None},
        {"date": begin, "end": end, "p": -1},
        {"date": begin, "end": end, "p": "1"},
        {"date": begin, "end": end, "p": True},
        {"date": begin, "end": end, "p": 1000},
    ]
    for resume in bad:
        fake = busy_days(-20, 0)
        pages, error = await drain(fake, cursor=cursor, resume=resume)
        assert error is None
        assert fake.calls[0] == (day(-4).isoformat(), 0), resume  # from the cursor, 3 days back
        assert len(pages) == 10


async def test_available_is_the_number_of_papers_the_day_lists_so_far() -> None:
    papers = {YESTERDAY.isoformat(): [row_of(f"2611.{n:05d}", YESTERDAY) for n in range(120)]}
    pages = await pages_of(FakeHf(papers), config={"first_lookback_days": 1})
    assert [p.available for p in pages] == [100, 120, 120, 0]  # p=0, p=1, empty; then today


async def test_validators_use_the_cache_key_and_only_when_the_answer_has_some() -> None:
    plain = busy_days(-1, 0)
    pages = await pages_of(plain, config={"first_lookback_days": 1})
    assert all(p.validators == () for p in pages)

    def with_etag(request: httpx.Request) -> httpx.Response:
        answer = plain(request)
        return httpx.Response(
            200,
            content=answer.content,
            headers={"ETag": '"abc"', "Last-Modified": "Mon, 30 Nov 2026 10:00:00 GMT"},
        )

    pages = await pages_of(with_etag, config={"first_lookback_days": 1})
    urls = [p.validators[0][0] for p in pages[:2]]
    assert urls == [
        f"{LISTING}?date={day(-1).isoformat()}&limit=100&p=0",
        f"{LISTING}?date={day(-1).isoformat()}&limit=100&p=1",
    ]
    assert pages[0].validators[0][1:] == ('"abc"', "Mon, 30 Nov 2026 10:00:00 GMT")


# --- a day that fails or looks wrong ----------------------------------------------------------


async def test_a_failing_day_yields_the_days_before_it_and_names_itself_in_the_resume() -> None:
    fake = busy_days(-9, 0)
    fake.broken[day(-2).isoformat()] = 500
    pages, error = await drain(fake, cursor={"date": day(-1).isoformat()})
    assert isinstance(error, FetchError) and not isinstance(error, BudgetExhaustedError)
    assert len(pages) == 4  # days -4 and -3 (papers, then the empty answer) are handed over
    assert pages[-1].resume == {"date": day(-2).isoformat(), "end": TODAY.isoformat(), "p": 0}
    assert cursor_dates(pages) == [YESTERDAY.isoformat()] * 2


async def test_a_day_that_is_not_a_listing_is_a_source_error_after_the_days_before_it() -> None:
    fake = busy_days(-9, 0)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["date"] == day(-2).isoformat():
            return httpx.Response(200, content=b'{"error": "rate limited"}')
        return fake(request)

    pages, error = await drain(answer, cursor={"date": day(-5).isoformat()})
    assert isinstance(error, SourceError) and day(-2).isoformat() in str(error)
    assert len(pages) == 12  # days -8 to -3, the ones before the bad one, are handed over
    assert pages[-1].resume == {"date": day(-2).isoformat(), "end": TODAY.isoformat(), "p": 0}


async def test_budget_exhausted_passes_through_with_its_delay() -> None:
    fake = busy_days(-9, 0)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["date"] == day(-1).isoformat():
            return httpx.Response(429, headers={"Retry-After": "600"})
        return fake(request)

    pages, error = await drain(answer, cursor={"date": day(-1).isoformat()})
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 600
    assert len(pages) == 6 and all(p.warnings == () for p in pages)


async def test_a_weekday_before_today_with_no_papers_is_a_warning_not_ok() -> None:
    # day(-1) is Monday 30 November. A listing that is empty on a weekday may be a wrong answer.
    assert YESTERDAY.weekday() == 0
    fake = busy_days(-9, 0)
    fake.papers[YESTERDAY.isoformat()] = []
    pages = await pages_of(fake, cursor={"date": day(-2).isoformat()})
    (warned,) = [p for p in pages if p.warnings]
    assert YESTERDAY.isoformat() in warned.warnings[0] and "no papers" in warned.warnings[0]
    assert not warned.records
    assert warned.resume is not None  # the run goes on


async def test_an_empty_weekday_is_read_again_by_the_next_run_however_old() -> None:
    # Final review finding 4: in a catch-up from day(-10), Monday 23 November (day(-8)) answers
    # empty by mistake. The cursor reaches yesterday; the next run must still read 23 November
    # again, although it is far outside the three-day overlap.
    monday = day(-8)
    assert monday.weekday() == 0
    fake = busy_days(-12, 0)
    listed = fake.papers[monday.isoformat()]
    fake.papers[monday.isoformat()] = []
    first = await pages_of(fake, cursor={"date": day(-10).isoformat()})
    assert any(monday.isoformat() in w for p in first for w in p.warnings)
    cursor = [p.cursor for p in first if p.cursor is not None][-1]
    assert cursor["date"] == YESTERDAY.isoformat()

    fake.papers[monday.isoformat()] = listed  # the listing answers properly now
    fake.requests.clear()
    second = await pages_of(fake, cursor=dict(cursor))
    assert monday.isoformat() in fake.dates
    read = {r.external_id for p in second for r in p.records}
    assert {row["paper"]["id"] for row in listed} <= read
    # Read to its end, the day is no longer pending: a third run reads only the overlap.
    last = [p.cursor for p in second if p.cursor is not None][-1]
    assert last == {"date": YESTERDAY.isoformat()}


async def test_an_empty_weekday_that_is_empty_again_is_believed() -> None:
    monday = day(-8)
    fake = busy_days(-12, 0)
    fake.papers[monday.isoformat()] = []
    first = await pages_of(fake, cursor={"date": day(-10).isoformat()})
    cursor = [p.cursor for p in first if p.cursor is not None][-1]
    second = await pages_of(fake, cursor=dict(cursor))
    assert all(p.warnings == () for p in second)  # retried and empty again: confirmed
    assert [p.cursor for p in second if p.cursor is not None][-1] == {"date": YESTERDAY.isoformat()}


async def test_weekends_and_today_may_be_empty_without_a_warning() -> None:
    assert day(-2).weekday() == 6 and day(-3).weekday() == 5  # 29 and 28 November
    fake = busy_days(-9, 0)
    fake.papers[day(-2).isoformat()] = []
    fake.papers[day(-3).isoformat()] = []
    fake.papers[TODAY.isoformat()] = []  # the listing of today fills during the day
    pages = await pages_of(fake, cursor={"date": day(-1).isoformat()})
    assert all(p.warnings == () for p in pages)
    assert len(pages) == 7  # two days with papers (two answers each), three empty (one each)


async def test_a_day_of_120_papers_is_read_over_pages_until_an_empty_answer() -> None:
    day_ = YESTERDAY.isoformat()
    fake = FakeHf({day_: [row_of(f"2611.{n:05d}", YESTERDAY) for n in range(120)]})
    pages = await pages_of(fake, config={"first_lookback_days": 1})
    assert fake.calls[:3] == [(day_, 0), (day_, 1), (day_, 2)]
    assert [len(p.records) for p in pages[:3]] == [100, 20, 0]
    stored_ids = {r.external_id for p in pages for r in p.records}
    assert len(stored_ids) == 120
    assert [p.cursor for p in pages[:3]] == [None, None, {"date": day_}]  # read after p=2
    assert all(p.warnings == () for p in pages)


async def test_an_api_that_clamps_limit_loses_nothing() -> None:
    day_ = YESTERDAY.isoformat()
    fake = FakeHf({day_: [row_of(f"2611.{n:05d}", YESTERDAY) for n in range(120)]}, clamp=80)
    pages = await pages_of(fake, config={"first_lookback_days": 1})
    assert len({r.external_id for p in pages for r in p.records}) == 120
    assert all(p.warnings == () for p in pages)  # no guess about a maximum is needed


async def test_a_failure_at_p1_yields_p0_first_and_leaves_the_day_unread() -> None:
    day_ = YESTERDAY.isoformat()
    fake = FakeHf({day_: [row_of(f"2611.{n:05d}", YESTERDAY) for n in range(120)]})
    fake.broken_at[(day_, 1)] = 500
    pages, error = await drain(fake, cursor={"date": day(-3).isoformat()}, resume=None)
    assert isinstance(error, FetchError)
    assert len(pages[-1].records) == 100  # p=0, handed over (P7)
    assert pages[-1].cursor is None  # the day is not read: the cursor stays
    assert pages[-1].resume == {"date": day_, "end": TODAY.isoformat(), "p": 1}
    assert all(date.fromisoformat(c) < YESTERDAY for c in cursor_dates(pages))


async def test_an_api_that_ignores_p_is_a_source_error_not_an_endless_loop() -> None:
    rows = [row_of(f"2611.{n:05d}", YESTERDAY) for n in range(3)]

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(rows).encode())

    pages, error = await drain(answer, config={"first_lookback_days": 1})
    assert isinstance(error, SourceError) and "ignores p" in str(error)
    assert len(pages) == 1  # the first answer was handed over


async def test_a_day_of_more_pages_than_the_cap_is_a_source_error() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["p"])
        rows = [row_of(f"2611.{page:03d}{k:02d}", YESTERDAY) for k in range(2)]
        return httpx.Response(200, content=json.dumps(rows).encode())

    pages, error = await drain(answer, config={"first_lookback_days": 1})
    assert isinstance(error, SourceError) and "pages" in str(error)
    assert len(pages) == hf_papers.MAX_DAY_PAGES - 1


# --- end to end through run_source -------------------------------------------------------------


@pytest.fixture
def source_db(db: Database) -> Database:
    with db.write() as s:
        s.add(
            Source(
                key="hf_daily_papers",
                name="Hugging Face daily papers",
                role="technology",
                connector="hf_daily_papers",
                config={},
                state="active",
                interval_s=6 * 3600,
                created_at=NOW,
                hosts=["huggingface.co"],
            )
        )
    return db


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows = list(s.scalars(select(model)))
        s.expunge_all()
        return rows


async def test_a_run_stores_every_paper_and_the_next_run_rereads_without_duplicating(
    source_db: Database, tmp_path: Path
) -> None:
    fake = busy_days(-9, 0)
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(
        source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW
    )
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 16, 16)
    row = stored(source_db, Source)[0]
    assert row.resume is None and row.cursor == {"date": YESTERDAY.isoformat()}
    ids = {(i.scheme, i.value) for i in stored(source_db, ItemId)}
    assert ("arxiv", f"2611.{day(-3).toordinal() % 1000:03d}00") in ids

    fake.requests.clear()
    again = await intake.run_source(
        source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW
    )
    assert (again.outcome, again.items_new) == ("ok", 0)
    assert fake.dates == [day(n).isoformat() for n in range(-4, 1)]  # three days before the cursor
    assert len(stored(source_db, Item)) == 16
    # The upvotes did not change: no new observation.
    assert len(stored(source_db, Observation)) == 16
    await fetcher.aclose()


async def test_a_paper_listed_late_on_an_earlier_day_is_found_by_the_next_run(
    source_db: Database, tmp_path: Path
) -> None:
    fake = busy_days(-9, 0)
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    await intake.run_source(source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW)
    late = row_of("2611.77777", day(-2), upvotes=9)
    fake.papers[day(-2).isoformat()].append(late)  # added after the day was read
    run = await intake.run_source(
        source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW
    )
    assert run.items_new == 1
    assert ("arxiv", "2611.77777") in {(i.scheme, i.value) for i in stored(source_db, ItemId)}
    await fetcher.aclose()


async def test_a_failing_day_stores_what_came_before_and_the_next_run_resumes_there(
    source_db: Database, tmp_path: Path
) -> None:
    fake = busy_days(-9, 0)
    fake.broken[day(-5).isoformat()] = 500
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(FetchError):
        await intake.run_source(source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW)
    row = stored(source_db, Source)[0]
    assert row.resume == {"date": day(-5).isoformat(), "end": TODAY.isoformat(), "p": 0}
    assert row.cursor == {"date": day(-6).isoformat()}  # read to the end: the day before
    assert stored(source_db, SourceRun)[0].outcome == "failed"
    assert len(stored(source_db, Item)) == 4  # days -7 and -6

    del fake.broken[day(-5).isoformat()]
    fake.requests.clear()
    run = await intake.run_source(
        source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW
    )
    assert run.outcome == "ok"
    assert fake.dates[0] == day(-5).isoformat()  # not the top of the window again
    assert len(stored(source_db, Item)) == 16
    await fetcher.aclose()


async def test_a_day_cut_by_a_failure_at_p1_is_finished_by_the_next_run(
    source_db: Database, tmp_path: Path
) -> None:
    day_ = YESTERDAY.isoformat()
    fake = FakeHf({day_: [row_of(f"2611.{n:05d}", YESTERDAY) for n in range(120)]})
    fake.broken_at[(day_, 1)] = 500
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(FetchError):
        await intake.run_source(source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW)
    row = stored(source_db, Source)[0]
    assert row.resume == {"date": day_, "end": TODAY.isoformat(), "p": 1}
    # Yesterday is not in it. The fake lists nothing on 24 to 27 November, weekdays: they wait
    # in "pending" for a second read (final review, finding 4).
    pending = [day(n).isoformat() for n in range(-7, -3)]
    assert row.cursor == {"date": day(-2).isoformat(), "pending": pending}
    assert len(stored(source_db, Item)) == 100

    fake.broken_at.clear()
    fake.requests.clear()
    run = await intake.run_source(
        source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW
    )
    assert run.outcome == "ok" and fake.calls[0] == (day_, 1)
    assert len(stored(source_db, Item)) == 120
    assert stored(source_db, Source)[0].cursor == {"date": day_, "pending": pending}
    await fetcher.aclose()


async def test_a_429_defers_the_run_and_keeps_the_position(
    source_db: Database, tmp_path: Path
) -> None:
    fake = busy_days(-9, 0)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["date"] == day(-3).isoformat():
            return httpx.Response(429)
        return fake(request)

    fetcher = make_fetcher(answer)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater) as deferred:
        await intake.run_source(source_db, fetcher, settings, "hf_daily_papers", clock=lambda: NOW)
    assert deferred.value.delay_s == 900
    row = stored(source_db, Source)[0]
    assert row.resume == {"date": day(-3).isoformat(), "end": TODAY.isoformat(), "p": 0}
    assert stored(source_db, SourceRun)[0].outcome == "partial"
    await fetcher.aclose()


def test_the_module_constants_are_the_ones_the_task_names() -> None:
    assert hf_papers.OVERLAP_DAYS == 3 and hf_papers.PAGE_LIMIT == 100
