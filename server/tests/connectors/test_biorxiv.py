"""The bioRxiv and medRxiv connector: one window of dates, read by offset until its total."""

from __future__ import annotations

import json
import re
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
from tnl.connectors import CONNECTORS, base
from tnl.connectors.base import SourceError
from tnl.connectors.biorxiv import BiorxivConnector, parse, parse_page
from tnl.db import Database
from tnl.db.models import Item, ItemId, Link, Source, SourceRun
from tnl.fetch.client import BudgetExhaustedError, Fetcher, FetchError, HostPolicy
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = NOW.date()  # 2026-12-01
YESTERDAY = TODAY - timedelta(days=1)
TWO_FULL_DATES = re.compile(r"/details/(biorxiv|medrxiv)/\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}/\d+$")


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def paper(
    n: int, listed: date, *, server: str = "bioRxiv", published: str = "NA"
) -> dict[str, Any]:
    return {
        "title": f"Paper {n}",
        "authors": "Doe, J.; Roe, R.;Poe, E.",
        "author_corresponding": "J Doe",
        "doi": f"10.1101/2026.11.{n:02d}.{100000 + n}",
        "date": listed.isoformat(),
        "version": "1",
        "type": "new results",
        "category": "neuroscience",
        "abstract": f"Abstract of paper {n}.",
        "published": published,
        "server": server,
    }


@dataclass
class FakeBio:
    """The API as a mock transport: ``papers`` lists the records oldest first; a window selects
    by date and pages of ``size`` records are served by offset."""

    papers: list[dict[str, Any]]
    size: int = 5
    server: str = "biorxiv"
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def seen(self) -> list[tuple[str, str, int]]:
        out = []
        for r in self.requests:
            _, _, _, first, last, offset = r.url.path.split("/")
            out.append((first, last, int(offset)))
        return out

    def window(self, first: str, last: str) -> list[dict[str, Any]]:
        return [p for p in self.papers if first <= p["date"] <= last]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        _, _, server, first, last, offset = request.url.path.split("/")
        assert server == self.server
        rows = self.window(first, last)
        chosen = rows[int(offset) : int(offset) + self.size]
        if not chosen:
            body: dict[str, Any] = {"messages": [{"status": "no posts found"}], "collection": []}
        else:
            body = {
                "messages": [
                    {
                        "status": "ok",
                        "category": "all",
                        "interval": f"{first}:{last}",
                        "cursor": int(offset),
                        "count": len(chosen),
                        "count_new_papers": str(len(rows)),
                        "total": str(len(rows)),
                    }
                ],
                "collection": chosen,
            }
        return httpx.Response(200, content=json.dumps(body).encode())


def busy(first: int, last: int, per_day: int = 3) -> FakeBio:
    papers = []
    n = 0
    for offset in range(first, last + 1):
        for _ in range(per_day):
            n += 1
            papers.append(paper(n, day(offset)))
    return FakeBio(papers)


def make_fetcher(handler: Callable[[httpx.Request], httpx.Response]) -> Fetcher:
    async def no_sleep(_: float) -> None:
        return None

    return Fetcher(
        transport=httpx.MockTransport(handler),
        policies={"api.biorxiv.org": HostPolicy(0.0)},
        retries=0,
        sleep=no_sleep,
    )


async def drain(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    server: str = "biorxiv",
    cursor: dict[str, Any] | None = None,
    resume: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    now: datetime = NOW,
) -> tuple[list[Page], BaseException | None]:
    fetcher = make_fetcher(handler)
    pages: list[Page] = []
    try:
        async for page in BiorxivConnector().pages(
            config={"server": server, **(config or {})},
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


# --- parsing ---------------------------------------------------------------------------------


def test_parse_biorxiv_fixture() -> None:
    records, rejected = parse(fixture("biorxiv_page.json"))
    assert rejected == []
    assert [r.external_id for r in records] == [
        "10.64898/2026.11.18.767490",
        "10.1101/2023.10.14.562359",
        "10.64898/2026.11.12.766055",
    ]
    first = records[0]
    assert first.kind == "preprint"
    assert first.ids == (("doi", "10.64898/2026.11.18.767490"),)
    assert first.url == "https://www.biorxiv.org/content/10.64898/2026.11.18.767490v2"
    assert first.version == "v2"
    assert first.title.startswith("Baseline Predictors of Craving Reduction")
    assert first.body.startswith("BackgroundAlcohol craving")
    assert first.authors[:3] == ("Kang, J.", "Choi, J.-S.", "Jung, Y.-C.")
    assert first.published_at == datetime(2026, 11, 27, tzinfo=UTC)
    assert [(o.kind, o.value, o.only_on_change) for o in first.observations] == [
        ("category", "neuroscience", True)
    ]
    assert first.links == ()
    assert first.raw is not None and first.raw["doi"] == "10.64898/2026.11.18.767490"
    assert records[2].observations[0].value == "bioinformatics"


def test_the_envelope_gives_the_total_and_the_row_count() -> None:
    page = parse_page(fixture("biorxiv_page.json"))
    assert (page.total, page.rows) == (830, 3)  # the capture's total is for the whole window


def test_medrxiv_rows_link_to_the_medrxiv_host() -> None:
    rows = [paper(1, day(-1), server="medRxiv")]
    body = {"messages": [{"status": "ok", "total": "1", "count": 1}], "collection": rows}
    (record,), _ = parse(json.dumps(body).encode())
    assert record.url == "https://www.medrxiv.org/content/10.1101/2026.11.01.100001v1"


def test_published_doi_becomes_a_link() -> None:
    rows = [
        paper(1, day(-1), published="10.1038/S41586-026-00001-1"),
        paper(2, day(-1), published="NA"),
        paper(3, day(-1), published="not a doi"),
    ]
    body = {"messages": [{"status": "ok", "total": "3", "count": 3}], "collection": rows}
    records, rejected = parse(json.dumps(body).encode())
    assert rejected == []
    assert records[0].links == (("published_as", "doi", "10.1038/s41586-026-00001-1"),)
    assert records[1].links == ()
    assert records[2].links == ()


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = paper(1, day(-1))
    row["abstract"] = (
        "Extends arXiv:2501.01234v2, code at github.com/acme/widget and 10.1000/xyz.5."
    )
    row["title"] = "Follow-up of https://arxiv.org/abs/2502.00001"
    body = {"messages": [{"status": "ok", "total": "1", "count": 1}], "collection": [row]}
    (record,), _ = parse(json.dumps(body).encode())
    wanted = ids_from_text(f"{record.title}\n{record.body}")
    assert len(wanted) == 4
    assert record.links == tuple(("mentions", scheme, value) for scheme, value in wanted)


def test_dates_without_a_leading_zero_are_read() -> None:
    row = paper(1, day(-1))
    row["date"] = "2026-8-7"
    body = {"messages": [{"status": "ok", "total": "1", "count": 1}], "collection": [row]}
    (record,), _ = parse(json.dumps(body).encode())
    assert record.published_at == datetime(2026, 8, 7, tzinfo=UTC)


def test_missing_envelope_raises_source_error() -> None:
    ok = {"status": "ok", "total": "1", "count": 1}
    for payload in (
        b"<html>Service unavailable</html>",
        b"",
        b"null",
        b"[]",
        b'{"collection": []}',
        b'{"messages": [], "collection": []}',
        b'{"messages": [{"status": "ok", "total": "1"}]}',  # no collection
        json.dumps({"messages": [ok], "collection": {"a": 1}}).encode(),
        json.dumps({"messages": [{"status": "ok"}], "collection": []}).encode(),  # no total
        json.dumps({"messages": [{"status": "ok", "total": "many"}], "collection": []}).encode(),
        b'{"messages": [{"status": "ok", "total": "1"}], "collection": [{"doi": "10.1101/x',
    ):
        with pytest.raises(SourceError):
            parse(payload)


def test_a_one_page_answer_to_the_short_interval_has_no_total_and_is_refused() -> None:
    # The capture of ".../details/biorxiv/1d" (2026-12-01): data, but no total and no cursor.
    body = {"messages": [{"status": "ok", "category": "all"}], "collection": [paper(1, day(-1))]}
    with pytest.raises(SourceError, match="total"):
        parse(json.dumps(body).encode())


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows = json.loads(fixture("biorxiv_page.json"))
    del rows["collection"][1]["doi"]
    rows["collection"].append("not a row")
    bad_date = paper(9, day(-1))
    bad_date["date"] = "last week"
    rows["collection"].append(bad_date)
    no_server = paper(8, day(-1))
    del no_server["server"]
    rows["collection"].append(no_server)
    records, rejected = parse(json.dumps(rows).encode())
    assert [r.external_id for r in records] == [
        "10.64898/2026.11.18.767490",
        "10.64898/2026.11.12.766055",
    ]
    assert len(rejected) == 4
    assert rejected[0].raw["title"].startswith("Enhanced KNa1.1")  # the whole row
    assert "doi" in rejected[0].reason
    assert rejected[1].raw == {"row": "not a row"}
    assert "date" in rejected[2].reason
    assert "server" in rejected[3].reason


def test_biorxiv_error_text_with_http_200_raises_source_error() -> None:
    with pytest.raises(SourceError, match="Both dates must be in yyyy-mm-dd format"):
        parse(fixture("biorxiv_error.json"))


def test_the_empty_day_answer_is_a_page_with_no_rows_and_no_total() -> None:
    page = parse_page(fixture("biorxiv_empty_day.json"))
    assert (page.total, page.rows, page.records, page.rejected) == (0, 0, [], [])
    assert page.empty_window


# --- config ----------------------------------------------------------------------------------


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = busy(-3, 0)
    for config in ({"server": "arxiv"}, {"server": None}, {"first_lookback_days": 0}):
        fetcher = make_fetcher(fake)
        pages: list[Page] = []
        with pytest.raises(SourceError, match="config error"):
            async for page in BiorxivConnector().pages(
                config=config,
                cursor=None,
                resume=None,
                fetcher=fetcher,
                now=NOW,
                settings=Settings(data_dir=Path(".")),
            ):
                pages.append(page)
        await fetcher.aclose()
        assert pages == [] and fake.requests == []


def test_the_registry_rows_are_valid_and_registered() -> None:
    rows = {e.key: e for e in load_registry() if e.connector == "biorxiv"}
    assert set(rows) == {"biorxiv", "medrxiv"}
    for key, entry in rows.items():
        assert entry.config["server"] == key
        assert entry.interval_s == 12 * 3600
        assert "api.biorxiv.org" in entry.hosts and f"www.{key}.org" in entry.hosts
    assert isinstance(CONNECTORS["biorxiv"], BiorxivConnector)
    assert BiorxivConnector().snapshot is False


# --- the request -----------------------------------------------------------------------------


async def test_biorxiv_always_sends_two_full_dates() -> None:
    fake = busy(-9, 0)
    for cursor in (None, {"date": YESTERDAY.isoformat()}, {"date": day(-3).isoformat()}):
        fake.requests.clear()
        await pages_of(fake, cursor=cursor)
        assert fake.requests
        for request in fake.requests:
            assert TWO_FULL_DATES.search(request.url.path), request.url.path
            assert request.url.scheme == "https" and request.url.host == "api.biorxiv.org"
            assert request.url.query == b"" and request.headers["user-agent"] == "tnl/0.1"
            assert "if-none-match" not in request.headers


async def test_a_window_of_one_day_still_sends_two_dates() -> None:
    fake = busy(-9, 0)
    pages, error = await drain(
        fake,
        resume={
            "server": "biorxiv",
            "from": TODAY.isoformat(),
            "to": TODAY.isoformat(),
            "offset": 0,
            "total": None,
        },  # fmt: skip
    )
    assert error is None and pages
    assert fake.seen[0][:2] == (TODAY.isoformat(), TODAY.isoformat())
    assert TWO_FULL_DATES.search(fake.requests[0].url.path)


async def test_the_window_begins_seven_days_before_the_cursors_day_and_ends_today() -> None:
    fake = busy(-12, 0)
    begin = (day(-3) - timedelta(days=7)).isoformat()  # the overlap, as NSF and NIH have it
    await pages_of(fake, cursor={"date": day(-3).isoformat()})
    assert fake.seen[0] == (begin, TODAY.isoformat(), 0)
    assert {(a, b) for a, b, _ in fake.seen} == {(begin, TODAY.isoformat())}


async def test_a_record_dated_before_the_cursor_is_read_by_the_next_run() -> None:
    # A record the last run did not read (dated 3 days before the cursor it left) is inside the
    # next window: the overlap re-reads it, and storing is idempotent.
    missed = paper(1, day(-4))
    fake = FakeBio([missed, paper(2, day(-1))])
    cursor = {"date": day(-1).isoformat()}
    first = await pages_of(FakeBio([paper(2, day(-1))]), cursor=cursor)
    assert first[-1].cursor == {"date": YESTERDAY.isoformat()}
    pages = await pages_of(fake, cursor=cursor)
    assert missed["doi"] in {r.external_id for p in pages for r in p.records}


async def test_first_run_looks_back_seven_days() -> None:
    fake = busy(-9, 0)
    await pages_of(fake)
    assert fake.seen[0][:2] == (day(-7).isoformat(), TODAY.isoformat())


async def test_first_lookback_days_comes_from_the_config() -> None:
    fake = busy(-9, 0)
    await pages_of(fake, config={"first_lookback_days": 2})
    assert fake.seen[0][:2] == (day(-2).isoformat(), TODAY.isoformat())


async def test_an_unreadable_cursor_is_a_first_run() -> None:
    for cursor in ({"date": "yesterday"}, {"date": 5}, {}, {"date": None}):
        fake = busy(-9, 0)
        await pages_of(fake, cursor=cursor)
        assert fake.seen[0][0] == day(-7).isoformat(), cursor


# --- paging ----------------------------------------------------------------------------------


async def test_biorxiv_pages_until_total() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)  # 12 records, 5 a page
    pages = await pages_of(fake)
    assert [o for _, _, o in fake.seen] == [0, 5, 10]  # no request at 12
    assert [len(p.records) for p in pages] == [5, 5, 2]
    assert {p.available for p in pages} == {12}


async def test_a_list_that_ends_on_a_page_boundary_ends_the_window() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 11)], size=5)
    pages = await pages_of(fake)
    assert [o for _, _, o in fake.seen] == [0, 5]
    assert pages[-1].resume is None


async def test_the_offset_rises_by_the_pages_record_count() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=4)
    fake_short = FakeBio(fake.papers, size=3)
    await pages_of(fake_short)
    assert [o for _, _, o in fake_short.seen] == [0, 3, 6, 9]


async def test_biorxiv_cursor_is_only_on_the_last_page_and_is_yesterday() -> None:
    fake = busy(-9, 0, per_day=4)
    pages = await pages_of(fake, cursor={"date": day(-2).isoformat()})
    assert len(pages) > 2
    assert [p.cursor is None for p in pages] == [True] * (len(pages) - 1) + [False]
    assert pages[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_the_cursor_never_passes_yesterday_even_with_papers_dated_today() -> None:
    fake = FakeBio([paper(n, TODAY) for n in range(1, 4)], size=5)
    pages = await pages_of(fake, cursor={"date": YESTERDAY.isoformat()})
    assert pages[-1].cursor == {"date": YESTERDAY.isoformat()}
    # A paper dated in the future does not move it either (one dated in the window is there so
    # that the window is not empty).
    fake = FakeBio([paper(1, day(-3)), *[paper(n, day(5)) for n in range(2, 5)]], size=5)
    pages = await pages_of(fake)
    assert pages[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_a_cursor_in_the_future_does_not_move_forward() -> None:
    fake = busy(-9, 0)
    pages = await pages_of(fake, cursor={"date": day(5).isoformat()})
    # not past yesterday, less the overlap of 7 days
    assert fake.seen[0][:2] == ((YESTERDAY - timedelta(days=7)).isoformat(), TODAY.isoformat())
    assert pages[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_every_page_but_the_last_carries_resume_with_the_window_and_the_offset() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    pages = await pages_of(fake, cursor={"date": day(-1).isoformat()})
    begin = (YESTERDAY - timedelta(days=7)).isoformat()  # the cursor's day, less the overlap
    window = {"server": "biorxiv", "from": begin, "to": TODAY.isoformat()}
    assert [p.resume is None for p in pages] == [False, False, True]
    assert pages[0].resume == {**window, "offset": 5, "total": 12}
    assert pages[1].resume == {**window, "offset": 10, "total": 12}


async def test_resume_continues_where_the_last_page_stopped() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    first = (await pages_of(fake))[:1]
    stopped_at = first[-1].resume
    assert stopped_at is not None and stopped_at["offset"] == 5
    fake.requests.clear()
    pages = await pages_of(fake, resume=stopped_at)
    assert [o for _, _, o in fake.seen] == [5, 10]
    assert pages[-1].resume is None and pages[-1].cursor is not None


async def test_biorxiv_resume_continues_the_same_window_at_its_offset() -> None:
    # The run stopped on the 28th and goes on on the 30th: it reads the window it began with,
    # at the offset it had; the cursor then follows that window, not the new day.
    first, last = day(-4), day(-2)
    fake = FakeBio([paper(n, first) for n in range(1, 13)], size=5)
    resume = {
        "server": "biorxiv", "from": first.isoformat(), "to": last.isoformat(), "offset": 5,
        "total": 12,
    }  # fmt: skip
    pages = await pages_of(fake, cursor={"date": day(-6).isoformat()}, resume=resume)
    assert fake.seen == [
        (first.isoformat(), last.isoformat(), 5),
        (first.isoformat(), last.isoformat(), 10),
    ]
    assert TWO_FULL_DATES.search(fake.requests[0].url.path)
    # The window's own end day may have been filling then: the cursor stops the day before it.
    assert pages[-1].cursor == {"date": (last - timedelta(days=1)).isoformat()}


async def test_a_resume_that_does_not_fit_is_ignored() -> None:
    cursor = {"date": day(-2).isoformat()}
    good: dict[str, Any] = {
        "server": "biorxiv", "from": day(-2).isoformat(), "to": TODAY.isoformat(), "offset": 5,
        "total": 12,
    }  # fmt: skip
    bad: list[dict[str, Any]] = [
        {},
        {**good, "server": "medrxiv"},  # made for the other server
        {**good, "server": None},
        {**good, "from": "2026-11-xx"},
        {**good, "to": "soon"},
        {**good, "from": 5},
        {**good, "from": TODAY.isoformat(), "to": day(-2).isoformat()},  # begins after it ends
        {**good, "to": day(4).isoformat()},  # ends in the future
        {**good, "from": day(-400).isoformat()},  # a window no run makes
        {**good, "from": day(-12).isoformat(), "to": day(-10).isoformat()},  # long gone
        {**good, "offset": -1},
        {**good, "offset": "5"},
        {**good, "offset": True},
        {**good, "total": None},  # an offset without the total it was read under
        {**good, "total": 0},
        {**good, "total": "12"},
        {**good, "total": True},
        {**good, "offset": 12, "total": 12},  # nothing left to read in it
        {**good, "offset": 13},
    ]
    for resume in bad:
        fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
        await pages_of(fake, cursor=cursor, resume=resume)
        assert fake.seen[0] == (day(-9).isoformat(), TODAY.isoformat(), 0), resume


async def test_a_resume_at_offset_zero_without_a_total_is_accepted() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 4)], size=5)
    resume = {
        "server": "biorxiv",
        "from": day(-3).isoformat(),
        "to": TODAY.isoformat(),
        "offset": 0,
        "total": None,
    }
    await pages_of(fake, resume=resume)
    assert fake.seen[0] == (day(-3).isoformat(), TODAY.isoformat(), 0)


async def test_the_total_of_the_latest_page_decides_where_the_window_ends() -> None:
    # Final review finding 2 replaced "the first page's total decides": records that arrive
    # during the read can push unread ones past it, so the window reads on to 16.
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 17)], size=5)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        response = real(request)
        if request.url.path.endswith("/0"):
            body = json.loads(response.content)
            body["messages"][0]["total"] = "12"
            body["collection"] = body["collection"][:5]
            return httpx.Response(200, content=json.dumps(body).encode())
        return response

    pages = await pages_of(answer)
    assert [len(p.records) for p in pages] == [5, 5, 5, 1]  # offset 15 holds 1; 16 >= 16 ends it
    assert pages[-1].resume is None and pages[-1].cursor is not None


async def test_records_pushed_past_the_first_total_are_read_before_the_cursor_moves() -> None:
    # Final review finding 2: the window holds a, b, c, d (closed days). After the first page,
    # two records are inserted ahead of them; the page at offset 2 repeats a and b. Ending at
    # the first total (4) would move the cursor past c and d, which no later run reads.
    fake = FakeBio([paper(n, day(-3)) for n in range(1, 5)], size=2)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        response = real(request)
        if len(fake.requests) == 1:
            fake.papers[:0] = [paper(n, day(-3)) for n in (21, 22)]
        return response

    pages = await pages_of(answer, cursor={"date": day(-3).isoformat()})
    read = {r.external_id for p in pages for r in p.records}
    assert {paper(n, day(-3))["doi"] for n in range(1, 5)} <= read
    assert pages[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_a_total_that_shrinks_reads_the_window_again_from_its_start() -> None:
    # A record removed while the window is read shifts the unread ones down: one may be
    # skipped. The window ends without a cursor and the next run reads it again from offset 0.
    fake = FakeBio([paper(n, day(-3)) for n in range(1, 7)], size=2)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        response = real(request)
        if len(fake.requests) == 1:
            del fake.papers[0]
        return response

    cursor = {"date": day(-3).isoformat()}
    pages = await pages_of(answer, cursor=cursor)
    assert all(p.cursor is None for p in pages)
    begin = (day(-3) - timedelta(days=7)).isoformat()  # the cursor's day, less the overlap
    window = {"server": "biorxiv", "from": begin, "to": TODAY.isoformat()}
    assert pages[-1].resume == {**window, "offset": 0, "total": None, "restarts": 1}
    assert any("total" in w for p in pages for w in p.warnings)
    again = await pages_of(fake, cursor=cursor, resume=pages[-1].resume)
    assert again[-1].cursor == {"date": YESTERDAY.isoformat()} and again[-1].resume is None


async def test_a_shrink_seen_before_a_stop_is_kept_by_the_resume() -> None:
    # Re-review, new Critical: the run stops after the page that saw the total fall (a
    # skipped d); the total then rebounds. The resumed run must not move the cursor.
    papers = [paper(n, day(-3)) for n in range(1, 10)]  # a b c d e f g h i, 3 a page
    fake = FakeBio(list(papers), size=3)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        if len(fake.requests) == 1:
            del fake.papers[0]  # a is removed: d moves to offset 2, below the next offset 3
        return real(request)

    cursor = {"date": day(-3).isoformat()}
    first = (await pages_of(answer, cursor=cursor))[:2]  # the run stopped after two pages
    assert first[1].resume is not None
    fake.papers[:0] = [papers[0]]  # a comes back: the total rebounds to 9
    again = await pages_of(fake, cursor=cursor, resume=first[1].resume)
    assert all(p.cursor is None for p in again)  # d was never read: no cursor
    restart = again[-1].resume
    assert restart is not None and restart["offset"] == 0
    third = await pages_of(fake, cursor=cursor, resume=restart)
    read = {r.external_id for p in [*first, *again, *third] for r in p.records}
    assert papers[3]["doi"] in read
    assert third[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_an_empty_landing_page_of_a_resume_restarts_the_window() -> None:
    # Re-review, finding 2: the resume points past the end of a window that shrank; the empty
    # answer there used to fail every retry at the same offset.
    fake = FakeBio([paper(n, day(-3)) for n in range(1, 6)], size=3)
    window = {"server": "biorxiv", "from": day(-3).isoformat(), "to": TODAY.isoformat()}
    pages, error = await drain(
        fake, cursor={"date": day(-3).isoformat()}, resume={**window, "offset": 6, "total": 9}
    )
    assert isinstance(error, SourceError) and "offset 6" in str(error)
    assert len(pages) == 1 and pages[0].cursor is None
    assert pages[0].resume is not None and pages[0].resume["offset"] == 0
    again = await pages_of(fake, cursor={"date": day(-3).isoformat()}, resume=pages[0].resume)
    assert again[-1].cursor == {"date": YESTERDAY.isoformat()}


async def test_a_window_whose_total_keeps_falling_fails_after_a_few_restarts() -> None:
    # Re-review, new Important: a page that keeps under-reporting its total restarted the
    # window from zero for ever. After MAX_WINDOW_RESTARTS restarts the run fails.
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        response = real(request)
        if request.url.path.endswith("/5"):
            body = json.loads(response.content)
            body["messages"][0]["total"] = "10"  # agrees with its own records, below 12
            return httpx.Response(200, content=json.dumps(body).encode())
        return response

    resume: dict[str, Any] | None = None
    for _ in range(base.MAX_WINDOW_RESTARTS):
        pages = await pages_of(answer, resume=resume)
        assert all(p.cursor is None for p in pages) and pages[-1].resume is not None
        resume = dict(pages[-1].resume)
    pages, error = await drain(answer, resume=resume)
    assert isinstance(error, SourceError) and "restarted" in str(error)
    assert all(p.cursor is None for p in pages)


async def test_a_page_that_says_a_lower_total_does_not_end_the_window() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        response = real(request)
        if request.url.path.endswith("/5"):
            body = json.loads(response.content)
            body["messages"][0]["total"] = "6"  # a wrong, low total
            return httpx.Response(200, content=json.dumps(body).encode())
        return response

    pages = await pages_of(answer)
    assert [o for _, _, o in fake.seen] == [0, 5, 10]
    assert len(pages) == 3 and pages[1].cursor is None


async def test_validators_use_the_cache_key_and_only_when_the_answer_has_some() -> None:
    plain = FakeBio([paper(1, YESTERDAY)])
    assert (await pages_of(plain))[0].validators == ()

    def with_etag(request: httpx.Request) -> httpx.Response:
        answer = plain(request)
        return httpx.Response(
            200,
            content=answer.content,
            headers={"ETag": '"abc"', "Last-Modified": "Mon, 30 Nov 2026 10:00:00 GMT"},
        )

    pages = await pages_of(with_etag)
    (url, etag, modified) = pages[0].validators[0]
    assert (
        url
        == f"https://api.biorxiv.org/details/biorxiv/{day(-7).isoformat()}/{TODAY.isoformat()}/0"
    )
    assert (etag, modified) == ('"abc"', "Mon, 30 Nov 2026 10:00:00 GMT")


# --- an answer that does not hold the records it promised --------------------------------------


async def test_biorxiv_empty_day_is_ok_with_zero_records() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=fixture("biorxiv_empty_day.json"))

    # a window of two days: yesterday and today (a first run with one day of look-back)
    pages = await pages_of(answer, config={"first_lookback_days": 1})
    (page,) = pages
    assert page.records == () or list(page.records) == []
    assert page.warnings == () and page.resume is None
    assert page.cursor == {"date": YESTERDAY.isoformat()}
    assert page.available == 0


async def test_no_posts_found_for_a_window_longer_than_two_days_is_a_warning_without_a_cursor() -> (
    None
):
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=fixture("biorxiv_empty_day.json"))

    for cursor, days in (
        (None, 8),  # a first run: seven days back and today
        ({"date": day(-2).isoformat()}, 10),  # the cursor's day less 7, and today
        ({"date": day(-30).isoformat()}, 38),
    ):
        pages = await pages_of(answer, cursor=cursor)
        (page,) = pages
        assert page.cursor is None and page.resume is None and list(page.records) == []
        assert len(page.warnings) == 1
        assert "no posts found" in page.warnings[0] and f"{days} days" in page.warnings[0]
        assert "biorxiv" in page.warnings[0] and TODAY.isoformat() in page.warnings[0]


async def test_an_empty_page_while_offset_is_below_total_raises_source_error() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/5"):
            return httpx.Response(200, content=fixture("biorxiv_empty_day.json"))
        return real(request)

    pages, error = await drain(answer)
    assert isinstance(error, SourceError) and "empty page at offset 5" in str(error)
    assert "12" in str(error)
    # P7: the page in hand is yielded first, and it moved no cursor.
    assert len(pages) == 1 and pages[0].cursor is None and pages[0].resume is not None
    assert pages[0].resume["offset"] == 5


async def test_an_empty_collection_under_status_ok_is_not_an_empty_window() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        body = {"messages": [{"status": "ok", "total": "40", "count": 0}], "collection": []}
        return httpx.Response(200, content=json.dumps(body).encode())

    pages, error = await drain(answer)
    assert isinstance(error, SourceError) and "empty page at offset 0" in str(error)
    assert pages == []


async def test_a_total_of_zero_under_status_ok_is_not_an_empty_window_either() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        body = {"messages": [{"status": "ok", "total": "0", "count": 0}], "collection": []}
        return httpx.Response(200, content=json.dumps(body).encode())

    pages, error = await drain(answer)
    assert isinstance(error, SourceError) and pages == []


async def test_no_posts_found_after_the_first_page_is_an_error_not_the_end() -> None:
    # The window had records at offset 0; the same window answering "no posts found" at 5 is
    # not an empty day.
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/0"):
            return httpx.Response(200, content=fixture("biorxiv_empty_day.json"))
        return real(request)

    pages, error = await drain(answer)
    assert isinstance(error, SourceError)
    assert len(pages) == 1 and pages[0].cursor is None


async def test_error_text_with_http_200_fails_the_run_and_moves_nothing() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=fixture("biorxiv_error.json"))

    pages, error = await drain(answer, cursor={"date": day(-3).isoformat()})
    assert isinstance(error, SourceError) and "Both dates" in str(error)
    assert pages == []


async def test_a_failure_on_a_later_page_hands_over_the_earlier_pages_and_the_resume() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/10"):
            return httpx.Response(500)
        return real(request)

    pages, error = await drain(answer)
    assert isinstance(error, FetchError) and not isinstance(error, BudgetExhaustedError)
    assert len(pages) == 2 and all(p.cursor is None for p in pages)
    assert pages[-1].resume is not None and pages[-1].resume["offset"] == 10


async def test_budget_exhausted_passes_through_with_its_delay() -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    real = fake.__call__

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/5"):
            return httpx.Response(429, headers={"Retry-After": "600"})
        return real(request)

    pages, error = await drain(answer)
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 600
    assert len(pages) == 1 and pages[0].warnings == ()


# --- end to end through run_source -------------------------------------------------------------


def source_row(key: str, host: str) -> Source:
    return Source(
        key=key,
        name=key,
        role="technology",
        connector="biorxiv",
        config={"server": key},
        state="active",
        interval_s=12 * 3600,
        created_at=NOW,
        hosts=["api.biorxiv.org", host],
    )


@pytest.fixture
def source_db(db: Database) -> Database:
    with db.write() as s:
        s.add(source_row("biorxiv", "www.biorxiv.org"))
        s.add(source_row("medrxiv", "www.medrxiv.org"))
    return db


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows = list(s.scalars(select(model)))
        s.expunge_all()
        return rows


async def test_a_run_stores_every_paper_and_the_next_run_stores_nothing_again(
    source_db: Database, tmp_path: Path
) -> None:
    fake = busy(-3, 0)  # 12 papers over four days; 5 a page
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(source_db, fetcher, settings, "biorxiv", clock=lambda: NOW)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 3, 12)
    assert run.available == 12
    row = next(s for s in stored(source_db, Source) if s.key == "biorxiv")
    assert row.resume is None and row.cursor == {"date": YESTERDAY.isoformat()}
    assert len(stored(source_db, Item)) == 12

    fake.requests.clear()
    again = await intake.run_source(source_db, fetcher, settings, "biorxiv", clock=lambda: NOW)
    assert again.outcome == "ok"
    # From yesterday less the 7 days of overlap: the 12 papers are read again and are not new.
    assert fake.seen[0][:2] == ((YESTERDAY - timedelta(days=7)).isoformat(), TODAY.isoformat())
    assert (again.items_new, len(stored(source_db, Item))) == (0, 12)
    await fetcher.aclose()


async def test_an_empty_window_of_two_days_is_an_ok_run_with_nothing_new(
    source_db: Database, tmp_path: Path
) -> None:
    with source_db.write() as s:
        # no cursor and one day of look-back: the window is yesterday and today
        next(r for r in s.scalars(select(Source)) if r.key == "biorxiv").config = {
            "server": "biorxiv",
            "first_lookback_days": 1,
        }
    fetcher = make_fetcher(lambda r: httpx.Response(200, content=fixture("biorxiv_empty_day.json")))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(source_db, fetcher, settings, "biorxiv", clock=lambda: NOW)
    assert (run.outcome, run.items_new, run.available) == ("ok", 0, 0)
    row = next(s for s in stored(source_db, Source) if s.key == "biorxiv")
    assert row.cursor == {"date": YESTERDAY.isoformat()}
    await fetcher.aclose()


async def test_no_posts_found_for_a_longer_window_is_partial_and_the_cursor_stays(
    source_db: Database, tmp_path: Path
) -> None:
    kept = {"date": day(-6).isoformat()}  # a window of seven days
    with source_db.write() as s:
        next(r for r in s.scalars(select(Source)) if r.key == "biorxiv").cursor = kept
    fetcher = make_fetcher(lambda r: httpx.Response(200, content=fixture("biorxiv_empty_day.json")))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(source_db, fetcher, settings, "biorxiv", clock=lambda: NOW)
    assert (run.outcome, run.items_new, run.complete) == ("partial", 0, True)
    assert "no posts found" in (run.error or "")
    row = next(s for s in stored(source_db, Source) if s.key == "biorxiv")
    assert row.cursor == kept and row.resume is None
    await fetcher.aclose()


async def test_an_error_text_fails_the_run_and_keeps_the_cursor(
    source_db: Database, tmp_path: Path
) -> None:
    kept = {"date": day(-3).isoformat()}
    with source_db.write() as s:
        next(r for r in s.scalars(select(Source)) if r.key == "biorxiv").cursor = kept
    fetcher = make_fetcher(lambda r: httpx.Response(200, content=fixture("biorxiv_error.json")))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(SourceError):
        await intake.run_source(source_db, fetcher, settings, "biorxiv", clock=lambda: NOW)
    assert stored(source_db, SourceRun)[0].outcome == "failed"
    assert next(s for s in stored(source_db, Source) if s.key == "biorxiv").cursor == kept
    await fetcher.aclose()


async def test_medrxiv_papers_get_the_medrxiv_address_and_the_published_link_resolves(
    source_db: Database, tmp_path: Path
) -> None:
    published = "10.1016/j.cell.2026.10.001"
    rows = [
        paper(1, YESTERDAY, server="medRxiv", published=published),
        paper(2, YESTERDAY, server="medRxiv"),
    ]
    fake = FakeBio(rows, size=5, server="medrxiv")
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(source_db, fetcher, settings, "medrxiv", clock=lambda: NOW)
    assert run.items_new == 2
    urls = {(i.scheme, i.value) for i in stored(source_db, ItemId) if i.scheme == "url"}
    assert ("url", "https://www.medrxiv.org/content/10.1101/2026.11.01.100001v1") in urls
    (link,) = stored(source_db, Link)
    assert (link.rel, link.dst_scheme, link.dst_value) == ("published_as", "doi", published)
    await fetcher.aclose()


async def test_a_run_cut_by_the_page_cap_goes_on_from_its_resume(
    source_db: Database, tmp_path: Path
) -> None:
    fake = FakeBio([paper(n, YESTERDAY) for n in range(1, 13)], size=5)
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater):
        await intake.run_source(
            source_db, fetcher, settings, "biorxiv", clock=lambda: NOW, max_pages=1
        )
    row = next(s for s in stored(source_db, Source) if s.key == "biorxiv")
    assert row.resume is not None and row.resume["offset"] == 5 and row.cursor is None
    fake.requests.clear()
    run = await intake.run_source(source_db, fetcher, settings, "biorxiv", clock=lambda: NOW)
    assert run.outcome == "ok" and [o for _, _, o in fake.seen] == [5, 10]
    assert len(stored(source_db, Item)) == 12
    await fetcher.aclose()
