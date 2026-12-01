"""The arXiv connector: parsing the feed and paging the groups without losing a paper."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS, arxiv
from tnl.connectors.arxiv import ArxivConnector, groups_of, parse, parse_page
from tnl.connectors.base import SourceError
from tnl.db import Database
from tnl.db.models import (
    Item,
    ItemId,
    ItemSource,
    Link,
    Observation,
    RejectedRecord,
    Source,
    SourceRun,
)
from tnl.fetch.client import BudgetExhaustedError, Fetcher, HostPolicy
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

FIXTURES = Path(__file__).parent / "fixtures"
HEAD = (
    "<?xml version='1.0' encoding='UTF-8'?>\n"
    '<feed xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" '
    'xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns="http://www.w3.org/2005/Atom">\n'
)


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def search(*categories: str) -> str:
    return " OR ".join(f"cat:{c}" for c in categories)


GROUPS = {"g1": ["cs.AI"], "g2": ["cs.LG"], "g3": ["eess.SP"]}


def hours_ago(hours: float) -> datetime:
    return NOW - timedelta(hours=hours)


def entry_xml(arxiv_id: str, published: datetime, version: int = 1) -> str:
    stamp = published.strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        f"<entry><id>http://arxiv.org/abs/{arxiv_id}v{version}</id>"
        f"<title>Paper {arxiv_id}</title><summary>Summary of {arxiv_id}.</summary>"
        f"<published>{stamp}</published><updated>{stamp}</updated>"
        '<arxiv:primary_category term="cs.AI"/>'
        '<category term="cs.AI" scheme="http://arxiv.org/schemas/atom"/>'
        "<author><name>A. Author</name></author></entry>\n"
    )


def feed_xml(entries: list[str], total: int, start: int) -> bytes:
    return (
        HEAD
        + f"<opensearch:totalResults>{total}</opensearch:totalResults>"
        + f"<opensearch:startIndex>{start}</opensearch:startIndex>\n"
        + "".join(entries)
        + "</feed>"
    ).encode()


@dataclass
class FakeArxiv:
    """The API as a mock transport: per search, papers newest first, paged by ``start``.

    ``universe`` maps a search string to the publication times of its papers, newest first.
    ``broken`` maps a search string to the status it answers with.
    """

    universe: dict[str, list[datetime]]
    broken: dict[str, int] = field(default_factory=dict)
    answer_at_most: int | None = None  # a short page: never more entries than this
    seen: list[tuple[str, int]] = field(default_factory=list)  # (search, start) per request
    requests: list[httpx.Request] = field(default_factory=list)

    def ids(self, query: str) -> list[str]:
        base = 1000 * (sorted(self.universe).index(query) + 1)
        return [f"2611.{base + n:05d}" for n in range(len(self.universe[query]))]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        query, start, size = (
            params["search_query"],
            int(params["start"]),
            int(params["max_results"]),
        )
        self.seen.append((query, start))
        if query in self.broken:
            return httpx.Response(self.broken[query])
        times = self.universe[query]
        size = size if self.answer_at_most is None else min(size, self.answer_at_most)
        ids = self.ids(query)
        chosen = range(start, min(start + size, len(times)))
        entries = [entry_xml(ids[n], times[n]) for n in chosen]
        return httpx.Response(200, content=feed_xml(entries, len(times), start))


def newest_first(count: int, spacing_h: float = 12, newest_h: float = 1) -> list[datetime]:
    return [hours_ago(newest_h + spacing_h * n) for n in range(count)]


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(arxiv, "PAGE_SIZE", 5)


def make_fetcher(handler: Callable[[httpx.Request], httpx.Response]) -> Fetcher:
    async def no_sleep(_: float) -> None:
        return None

    return Fetcher(
        transport=httpx.MockTransport(handler),
        policies={"export.arxiv.org": HostPolicy(0.0)},
        retries=0,
        sleep=no_sleep,
    )


async def drain(
    fetcher: Fetcher,
    *,
    groups: dict[str, list[str]] | None = None,
    cursor: dict[str, Any] | None = None,
    resume: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> tuple[list[Page], BaseException | None]:
    """Every page the connector yields, and the exception that ended it (or None)."""
    config = {"groups": GROUPS if groups is None else groups, **(extra or {})}
    pages: list[Page] = []
    try:
        async for page in ArxivConnector().pages(
            config=config,
            cursor=cursor,
            resume=resume,
            fetcher=fetcher,
            now=NOW,
            settings=settings or Settings(data_dir=Path(".")),
        ):
            pages.append(page)
    except Exception as exc:
        return pages, exc
    finally:
        await fetcher.aclose()
    return pages, None


async def pages_of(fake: FakeArxiv, **kwargs: Any) -> list[Page]:
    pages, error = await drain(make_fetcher(fake), **kwargs)
    assert error is None, error
    return pages


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("arxiv_page.atom"))
    assert rejected == []
    assert [r.external_id for r in records] == ["2611.37957", "2611.37955", "2611.37953"]
    first = records[0]
    assert first.external_id == "2611.37957"
    assert first.version == "v1"
    assert first.kind == "preprint"
    assert first.url == "https://arxiv.org/abs/2611.37957"
    assert first.title.startswith("MultiVerse: A Trustworthy Tool-Use Benchmark")
    assert first.body.startswith("As agents improve, users delegate")
    assert first.authors[:3] == ("Sohee Yang", "Selcuk Gun", "Nora Kassner")
    assert len(first.authors) == 28
    assert first.published_at == datetime(2026, 11, 27, 18, 59, 57, tzinfo=UTC)
    assert first.ids == (("arxiv", "2611.37957"),)
    assert [(o.kind, o.value, o.only_on_change) for o in first.observations] == [
        ("categories", {"primary": "cs.AI", "all": ["cs.AI", "cs.CL"]}, True)
    ]
    assert first.links == ()
    assert first.raw is not None and first.raw["id"] == "http://arxiv.org/abs/2611.37957v1"
    # The primary category is the one the entry names, not the first tag.
    assert records[2].observations[0].value == {
        "primary": "stat.ML",
        "all": ["stat.ML", "cs.AI", "cs.LG"],
    }


def test_the_envelope_gives_the_total_and_the_row_count() -> None:
    page = parse_page(fixture("arxiv_page.atom"))
    assert (page.total, page.rows) == (256910, 3)
    empty = parse_page(fixture("arxiv_empty_page.atom"))
    assert (empty.total, empty.rows, empty.records) == (256910, 0, [])


def test_replaced_version_keeps_the_same_external_id() -> None:
    records, rejected = parse(fixture("arxiv_versions.atom"))
    assert rejected == []
    by_id = {r.external_id: r for r in records}
    assert by_id["2010.11929"].version == "v2"
    assert by_id["1706.03762"].version == "v7"
    assert by_id["1412.6980"].version == "v9"
    # The same paper at v3 is the same record identity; only the version label moves.
    changed = fixture("arxiv_versions.atom").replace(b"2010.11929v2", b"2010.11929v3")
    again = {r.external_id: r for r in parse(changed)[0]}
    assert again["2010.11929"].version == "v3"
    assert again["2010.11929"].url == by_id["2010.11929"].url


def test_arxiv_doi_becomes_a_doi_id() -> None:
    xml = fixture("arxiv_page.atom").replace(
        b'<arxiv:primary_category term="cs.AI"/>\n    <author>\n      <name>Anqi Li',
        b'<arxiv:primary_category term="cs.AI"/><arxiv:doi>10.1000/Example.7</arxiv:doi>\n'
        b"    <author>\n      <name>Anqi Li",
    )
    records, _ = parse(xml)
    assert records[1].ids == (("arxiv", "2611.37955"), ("doi", "10.1000/Example.7"))


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = _row_of_first_entry()
    row["summary"] = "Code at github.com/acme/widget, extends arXiv:2501.01234v2 and 10.1000/xyz.5."
    row["title"] = "Follow-up of https://arxiv.org/abs/2502.00001"
    record = arxiv.to_record(row)
    wanted = ids_from_text(f"{row['title']}\n{row['summary']}")
    assert len(wanted) == 4
    assert record.links == tuple(("mentions", scheme, value) for scheme, value in wanted)


def _row_of_first_entry() -> dict[str, Any]:
    import feedparser

    entry = feedparser.parse(fixture("arxiv_page.atom")).entries[0]
    return dict(arxiv._row(entry))


def test_old_style_ids_have_no_version_in_the_external_id() -> None:
    row = _row_of_first_entry()
    row["id"] = "http://arxiv.org/abs/hep-th/9901001v3"
    record = arxiv.to_record(row)
    assert (record.external_id, record.version) == ("hep-th/9901001", "v3")
    assert record.url == "https://arxiv.org/abs/hep-th/9901001"


def test_missing_envelope_raises_source_error() -> None:
    for payload in (
        b"<html><body>Service unavailable</body></html>",
        b"not xml at all",
        b"",
        HEAD.encode() + b"<entry><id>http://arxiv.org/abs/2611.00001v1</id></entry></feed>",
    ):
        with pytest.raises(SourceError, match="totalResults|not a complete feed"):
            parse(payload)


def test_an_error_entry_of_the_api_raises_source_error() -> None:
    payload = feed_xml(
        [
            "<entry><id>http://arxiv.org/api/errors#incorrect_id_format_for_1234</id>"
            "<title>Error</title><summary>incorrect id format for 1234</summary></entry>"
        ],
        total=1,
        start=0,
    )
    with pytest.raises(SourceError, match="incorrect id format"):
        parse(payload)


def test_a_feed_cut_off_half_way_raises_source_error() -> None:
    whole = fixture("arxiv_page.atom")
    with pytest.raises(SourceError, match="not a complete feed"):
        parse(whole[: len(whole) // 2])


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    xml = fixture("arxiv_page.atom").replace(
        b"<published>2026-11-27T18:59:52Z</published>", b"<published>soon</published>"
    )
    records, rejected = parse(xml)
    assert [r.external_id for r in records] == ["2611.37957", "2611.37953"]
    assert len(rejected) == 1
    assert "published" in rejected[0].reason
    assert rejected[0].raw["id"] == "http://arxiv.org/abs/2611.37955v1"  # the whole row
    assert rejected[0].raw["title"].startswith("Grounded in Imagination")

    no_id = fixture("arxiv_page.atom").replace(
        b"http://arxiv.org/abs/2611.37953v1</id>", b"http://example.org/other</id>"
    )
    records, rejected = parse(no_id)
    assert len(records) == 2 and len(rejected) == 1


# --- config ----------------------------------------------------------------------------------


def test_a_group_of_more_than_twelve_categories_is_a_config_error() -> None:
    thirteen = [f"cs.X{n}" for n in range(13)]
    with pytest.raises(SourceError, match="at most 12"):
        groups_of({"groups": {"big": thirteen}})
    assert len(groups_of({"groups": {"ok": thirteen[:12]}})["ok"]) == 12


def test_other_config_errors() -> None:
    for config in (
        {},
        {"groups": {}},
        {"groups": {"g": []}},
        {"groups": {"g": "cs.AI"}},
        {"groups": {"g": ["cs.AI OR cat:cs.LG"]}},
        {"groups": {"g": ["cs.AI", "cs.AI"]}},
    ):
        with pytest.raises(SourceError, match="config error"):
            groups_of(config)


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = FakeArxiv({})
    pages, error = await drain(make_fetcher(fake), groups={"big": [f"cs.X{n}" for n in range(13)]})
    assert isinstance(error, SourceError) and "at most 12" in str(error)
    assert pages == [] and fake.requests == []
    pages, error = await drain(make_fetcher(fake), extra={"first_lookback_days": 0})
    assert isinstance(error, SourceError) and "first_lookback_days" in str(error)


def test_the_registry_row_is_valid_and_registered() -> None:
    entry = next(e for e in load_registry() if e.key == "arxiv")
    groups = groups_of(entry.config)
    categories = {c for group in groups.values() for c in group}
    assert len(categories) == sum(len(g) for g in groups.values())  # none twice
    assert {"cs.AI", "cs.LG", "cs.SY", "eess.SP", "eess.AS", "quant-ph", "stat.ML"} <= categories
    assert len([c for c in categories if c.startswith("cs.")]) == 40
    assert len([c for c in categories if c.startswith("eess.")]) == 4
    assert entry.interval_s == 12 * 3600
    assert isinstance(CONNECTORS["arxiv"], ArxivConnector)


# --- the request -----------------------------------------------------------------------------


async def test_the_request_names_the_groups_categories_and_asks_newest_first() -> None:
    fake = FakeArxiv({search("cs.AI", "cs.LG"): newest_first(2)})
    await pages_of(fake, groups={"g": ["cs.AI", "cs.LG"]})
    (request,) = fake.requests
    assert request.url.scheme == "https" and request.url.host == "export.arxiv.org"
    assert request.url.path == "/api/query"
    assert dict(request.url.params) == {
        "search_query": "cat:cs.AI OR cat:cs.LG",
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "start": "0",
        "max_results": "200",
    }
    assert request.headers["user-agent"] == "tnl/0.1"


# --- paging ----------------------------------------------------------------------------------


def cursor_of(pages: list[Page]) -> dict[str, Any]:
    cursors = [p.cursor for p in pages if p.cursor is not None]
    assert cursors
    return dict(cursors[-1])


async def test_first_run_looks_back_seven_days(small_pages: None) -> None:
    times = newest_first(40)  # every 12 hours, 20 days
    fake = FakeArxiv({search("cs.AI"): times})
    pages = await pages_of(fake, groups={"g": ["cs.AI"]})
    # The 15th paper (index 14) is 169 hours old: the third page is the first with an entry
    # more than seven days old, and it ends the group.
    assert fake.seen == [(search("cs.AI"), 0), (search("cs.AI"), 5), (search("cs.AI"), 10)]
    assert len(pages) == 3
    assert [len(p.records) for p in pages] == [5, 5, 5]
    assert cursor_of(pages) == {"groups": {"g": times[0].isoformat()}}


async def test_first_lookback_days_comes_from_the_config(small_pages: None) -> None:
    fake = FakeArxiv({search("cs.AI"): newest_first(40)})
    await pages_of(fake, groups={"g": ["cs.AI"]}, extra={"first_lookback_days": 2})
    assert [start for _, start in fake.seen] == [0]  # index 4 is 49 hours old: older than 2 days


async def test_paging_stops_five_days_past_the_group_cursor(small_pages: None) -> None:
    times = newest_first(40)
    fake = FakeArxiv({search("cs.AI"): times})
    cursor = {"groups": {"g": hours_ago(25).isoformat()}}  # cutoff: 25 + 120 = 145 hours ago
    pages = await pages_of(fake, groups={"g": ["cs.AI"]}, cursor=cursor)
    # Index 12 is 145 hours old (not older); index 13 is 157: it sits on the third page.
    assert [start for _, start in fake.seen] == [0, 5, 10]
    assert len(pages) == 3
    assert [r.external_id for r in pages[-1].records][-1] == fake.ids(search("cs.AI"))[14]


async def test_the_page_that_holds_the_cutoff_is_stored_whole(small_pages: None) -> None:
    times = newest_first(40)
    fake = FakeArxiv({search("cs.AI"): times})
    pages = await pages_of(fake, groups={"g": ["cs.AI"]})
    # Entries older than the window on the last page are stored too: storing is idempotent.
    assert pages[-1].records[-1].published_at == times[14]


async def test_run_after_gap_pages_back_to_cursor(small_pages: None) -> None:
    times = newest_first(60, spacing_h=12)
    fake = FakeArxiv({search("cs.AI"): times})
    old = hours_ago(9 * 24)  # the cursor is nine days old
    pages = await pages_of(fake, groups={"g": ["cs.AI"]}, cursor={"groups": {"g": old.isoformat()}})
    # Pages go back to old - 5 days = 14 days: the first entry older than that is index 28
    # (337 hours), on page 5 (indexes 25 to 29).
    assert [start for _, start in fake.seen] == [0, 5, 10, 15, 20, 25]
    assert [len(p.records) for p in pages] == [5] * 6
    assert cursor_of(pages) == {"groups": {"g": times[0].isoformat()}}  # the newest, not `old`


async def test_the_cursor_never_moves_back(small_pages: None) -> None:
    times = newest_first(10)
    fake = FakeArxiv({search("cs.AI"): times})
    ahead = (NOW + timedelta(hours=3)).isoformat()
    pages = await pages_of(fake, groups={"g": ["cs.AI"]}, cursor={"groups": {"g": ahead}})
    assert cursor_of(pages)["groups"]["g"] == ahead


async def test_a_paper_dated_in_the_future_does_not_push_the_cursor_past_now(
    small_pages: None,
) -> None:
    times = [NOW + timedelta(days=30), *newest_first(3)]
    fake = FakeArxiv({search("cs.AI"): times})
    pages = await pages_of(fake, groups={"g": ["cs.AI"]})
    assert cursor_of(pages) == {"groups": {"g": NOW.isoformat()}}


async def test_empty_page_while_total_says_more_raises_source_error() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=fixture("arxiv_empty_page.atom"))

    pages, error = await drain(make_fetcher(answer), groups={"g": ["cs.AI"]})
    assert isinstance(error, SourceError)
    assert "every partition failed: g" in str(error)
    # The page in hand is a warning that names the cause, and it moved nothing.
    (warned,) = pages
    assert "empty page at start 0" in warned.warnings[0] and "256910" in warned.warnings[0]
    assert not warned.records and warned.cursor is None and warned.resume is None


async def test_a_list_that_ends_on_a_page_boundary_ends_the_group(small_pages: None) -> None:
    # The first page's total is 5 and the page held 5: the next offset equals it, no more request.
    fake = FakeArxiv({search("cs.AI"): newest_first(5, spacing_h=1)})
    pages = await pages_of(fake, groups={"g": ["cs.AI"]})
    assert fake.seen == [(search("cs.AI"), 0)]
    assert pages[0].resume is None and pages[0].available == 5


def odd_answers(fake: FakeArxiv, rule: Callable[[str, int], bytes | None]) -> Callable[..., Any]:
    """The fake API, except where ``rule(search, start)`` gives the body of the answer."""

    def answer(request: httpx.Request) -> httpx.Response:
        body = rule(request.url.params["search_query"], int(request.url.params["start"]))
        return fake(request) if body is None else httpx.Response(200, content=body)

    return answer


async def test_a_group_whose_first_page_says_zero_results_is_a_warning_not_ok(
    source_db: Database, tmp_path: Path
) -> None:
    fake = FakeArxiv({search("cs.AI"): []})
    kept = {"groups": {"g1": hours_ago(30).isoformat()}}
    pages, error = await drain(make_fetcher(fake), groups={"g1": ["cs.AI"]}, cursor=kept)
    assert isinstance(error, SourceError) and "every partition failed: g1" in str(error)
    (warned,) = pages
    assert "empty page at start 0" in warned.warnings[0]
    assert warned.cursor is None and warned.resume is None and not warned.records
    # Through run_source the run is failed, not "ok, 0 new".
    with source_db.write() as s:
        row = s.scalars(select(Source)).one()
        row.config = {"groups": {"g1": ["cs.AI"]}}
        row.cursor = kept
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(SourceError):
        await intake.run_source(source_db, fetcher, settings, "arxiv", clock=lambda: NOW)
    assert stored(source_db, SourceRun)[0].outcome == "failed"
    assert stored(source_db, Source)[0].cursor == kept
    await fetcher.aclose()


async def test_an_empty_page_after_the_first_ends_nothing_and_moves_no_cursor(
    small_pages: None,
) -> None:
    # The PC was off nine days. Pages 0 and 5 are read; the page at 10 is a valid feed with no
    # entries and a total of 0. Stopping there would set the cursor to the newest paper and
    # leave everything older than offset 10 unread.
    times = newest_first(60)
    universe = {search("cs.AI"): times, search("cs.LG"): newest_first(8, spacing_h=6)}
    fake = FakeArxiv(universe)
    old = hours_ago(9 * 24).isoformat()
    cursor = {"groups": {"g1": old}}
    empty = feed_xml([], total=0, start=10)
    answer = odd_answers(
        fake, lambda q, start: empty if q == search("cs.AI") and start >= 10 else None
    )
    pages, error = await drain(
        make_fetcher(answer), groups={"g1": ["cs.AI"], "g2": ["cs.LG"]}, cursor=cursor
    )
    assert error is None  # g2 went on
    (warned,) = [p for p in pages if p.warnings]
    assert "empty page at start 10" in warned.warnings[0]
    assert warned.cursor is None and warned.resume is not None and warned.resume["group"] == "g2"
    cursors = [p.cursor for p in pages if p.cursor is not None]
    assert len(cursors) == 1  # g2's last page only
    assert cursors[0]["groups"]["g1"] == old  # g1's entry is what it was
    assert [p.cursor for p in pages[:2]] == [None, None]  # g1's two full pages moved nothing


async def test_a_total_that_drops_below_what_was_read_is_a_warning(small_pages: None) -> None:
    for wrong_total in (9, 30):  # below start + rows (10), and below the first page's 40
        fake = FakeArxiv(
            {search("cs.AI"): newest_first(40), search("cs.LG"): newest_first(8, spacing_h=6)}
        )
        old = hours_ago(9 * 24).isoformat()
        entries = [entry_xml(f"2611.9{n:04d}", hours_ago(100 + n)) for n in range(5)]
        liar = feed_xml(entries, total=wrong_total, start=5)
        answer = odd_answers(
            fake, lambda q, start, liar=liar: liar if q == search("cs.AI") and start == 5 else None
        )
        pages, error = await drain(
            make_fetcher(answer),
            groups={"g1": ["cs.AI"], "g2": ["cs.LG"]},
            cursor={"groups": {"g1": old}},
        )
        assert error is None
        (warned,) = [p for p in pages if p.warnings]
        assert "totalResults" in warned.warnings[0] and warned.cursor is None
        assert [p.cursor["groups"]["g1"] for p in pages if p.cursor] == [old]


async def test_the_end_by_total_uses_the_total_of_the_latest_page(small_pages: None) -> None:
    # A later page may report a bigger total (papers arrived): the group reads on to it. The
    # Task 8 ruling "the first page's total decides" was withdrawn by the final review
    # (finding 1): ending at the first total loses the old tail that new papers pushed down.
    times = newest_first(50)
    fake = FakeArxiv({search("cs.AI"): times})
    ids = fake.ids(search("cs.AI"))

    def grown(start: int) -> bytes:
        entries = [entry_xml(ids[n], times[n]) for n in range(start, start + 5)]
        return feed_xml(entries, total=50 if start >= 35 else 40, start=start)

    answer = odd_answers(fake, lambda q, start: grown(start))
    pages = await pages_of_handler(
        answer, groups={"g": ["cs.AI"]}, extra={"first_lookback_days": 400}
    )
    assert len(pages) == 10  # 50 entries, 5 a page: the group ends at offset 50, not 40
    assert pages[0].resume is not None and pages[0].resume["total"] == 40
    assert pages[7].resume is not None and pages[7].resume["total"] == 50
    assert pages[-1].resume is None and pages[-1].cursor is not None


async def test_papers_arriving_mid_run_do_not_hide_the_old_tail(small_pages: None) -> None:
    # Final review finding 1: two new papers arrive after the first page. Newest first, they
    # push the two oldest papers to offsets 10 and 11, past the first page's total of 10. The
    # group must read on to the end the latest page reports, not stop at the first total.
    times = newest_first(10)
    fake = FakeArxiv({search("cs.AI"): times})
    ids = fake.ids(search("cs.AI"))
    arrivals = [NOW - timedelta(minutes=5), NOW - timedelta(minutes=10)]

    def answer(request: httpx.Request) -> httpx.Response:
        start = int(request.url.params["start"])
        if start == 0:
            return fake(request)
        listing = [(f"2612.{n:05d}", t) for n, t in enumerate(arrivals)] + list(
            zip(ids, times, strict=True)
        )
        chosen = listing[start : start + 5]
        entries = [entry_xml(i, t) for i, t in chosen]
        return httpx.Response(200, content=feed_xml(entries, len(listing), start))

    pages = await pages_of_handler(
        answer, groups={"g": ["cs.AI"]}, extra={"first_lookback_days": 400}
    )
    read = {r.external_id for p in pages for r in p.records}
    assert set(ids) <= read  # the two oldest, pushed to offsets 10 and 11, were read too
    assert pages[-1].cursor is not None and pages[-1].resume is None


async def pages_of_handler(handler: Callable[..., Any], **kwargs: Any) -> list[Page]:
    pages, error = await drain(make_fetcher(handler), **kwargs)
    assert error is None, error
    return pages


async def test_each_group_writes_the_whole_cursor_on_its_last_page(small_pages: None) -> None:
    universe = {search(c): newest_first(8, spacing_h=6) for c in ("cs.AI", "cs.LG", "eess.SP")}
    fake = FakeArxiv(universe)
    before = {"groups": {"g2": hours_ago(40).isoformat(), "gone": "2026-01-01T00:00:00+00:00"}}
    pages = await pages_of(fake, cursor=before)
    newest = newest_first(8, spacing_h=6)[0].isoformat()
    cursors = [p.cursor for p in pages if p.cursor is not None]
    assert len(cursors) == 3  # one per group, on that group's last page
    # g1 had no entry; g2's old one is replaced; the group the config no longer has stays.
    assert cursors[0] == {
        "groups": {"g1": newest, "g2": before["groups"]["g2"], "gone": "2026-01-01T00:00:00+00:00"}
    }
    assert cursors[1]["groups"] == {**cursors[0]["groups"], "g2": newest}
    assert cursors[2]["groups"] == {**cursors[1]["groups"], "g3": newest}
    assert [p.cursor is not None for p in pages] == [False, True, False, True, False, True]


async def test_every_page_but_the_last_carries_resume(small_pages: None) -> None:
    universe = {search(c): newest_first(8, spacing_h=6) for c in ("cs.AI", "cs.LG", "eess.SP")}
    pages = await pages_of(FakeArxiv(universe))
    assert [p.resume is None for p in pages] == [False] * 5 + [True]
    newest = newest_first(8, spacing_h=6)[0].isoformat()
    since = (NOW - timedelta(days=7)).isoformat()
    assert pages[0].resume == {
        "group": "g1", "query": search("cs.AI"), "start": 5, "newest": newest, "since": since,
        "total": 8,
    }  # fmt: skip
    # The last page of a group names the next group, at its start.
    assert pages[1].resume == {
        "group": "g2", "query": search("cs.LG"), "start": 0, "newest": None, "since": None,
        "total": None,
    }  # fmt: skip
    assert pages[-1].cursor is not None


async def test_resume_continues_in_the_same_group_at_the_same_start(small_pages: None) -> None:
    universe = {search(c): newest_first(30, spacing_h=6) for c in ("cs.AI", "cs.LG", "eess.SP")}
    fake = FakeArxiv(universe)
    first = (await pages_of(fake))[:3]  # a run that stopped after three pages
    stopped_at = first[-1].resume
    assert stopped_at is not None and stopped_at["group"] == "g1" and stopped_at["start"] == 15
    fake.seen.clear()
    pages = await pages_of(fake, resume=stopped_at)
    assert fake.seen[0] == (search("cs.AI"), 15)
    assert all(query != search("cs.AI") or start >= 15 for query, start in fake.seen)
    assert {q for q, _ in fake.seen} == set(universe)  # and then the groups after it
    # The group's newest from before the stop is kept, and its window ends where it began.
    group_end = next(p for p in pages if p.cursor is not None)
    assert group_end.cursor == {"groups": {"g1": stopped_at["newest"]}}


async def test_the_window_of_a_resumed_group_is_the_one_it_started_with(small_pages: None) -> None:
    times = newest_first(40)
    fake = FakeArxiv({search("cs.AI"): times})
    since = (NOW - timedelta(days=2)).isoformat()  # not the 7 days a fresh run would use
    resume = {"group": "g", "query": search("cs.AI"), "start": 0, "newest": None, "since": since}
    await pages_of(fake, groups={"g": ["cs.AI"]}, resume=resume)
    assert [start for _, start in fake.seen] == [0]  # index 4 (49 hours) is past two days


async def test_a_resume_naming_a_group_the_config_no_longer_has_is_ignored(
    small_pages: None,
) -> None:
    times = newest_first(40)
    fake = FakeArxiv({search("cs.AI"): times})
    cursor = {"groups": {"g": hours_ago(25).isoformat()}}
    gone = {"group": "old", "query": search("cs.AI"), "start": 10, "newest": None, "since": None}
    pages = await pages_of(fake, groups={"g": ["cs.AI"]}, cursor=cursor, resume=gone)
    assert [start for _, start in fake.seen] == [0, 5, 10]  # from the cursor, at the top
    assert len(pages) == 3


async def test_a_resume_made_for_another_search_or_unreadable_is_ignored(
    small_pages: None,
) -> None:
    # Offsets of one search mean nothing in another: reading on at 10 would skip 0 to 9.
    other = {"group": "g", "query": search("cs.LG"), "start": 10, "newest": None, "since": None}
    base = {"group": "g", "query": search("cs.AI"), "newest": None, "since": None}
    bad = [
        other,
        {**base, "start": -1},
        {**base, "start": "5"},
        {**base, "start": True},
        {**base, "start": 5, "newest": "yesterday", "total": 40},
        {**base, "start": 5, "since": "2026-11-01T00:00:00", "total": 40},  # no zone
        {**base, "start": 5},  # an offset without the total it was read under
        {**base, "start": 5, "total": 0},
        {**base, "start": 5, "total": True},
        {**base, "start": 5, "total": "40"},
        {"group": "g"},
        {},
    ]
    for resume in bad:
        fake = FakeArxiv({search("cs.AI"): newest_first(40)})
        await pages_of(fake, groups={"g": ["cs.AI"]}, resume=resume)
        assert fake.seen[0] == (search("cs.AI"), 0), resume


async def test_short_page_continues_from_start_plus_its_count(small_pages: None) -> None:
    fake = FakeArxiv({search("cs.AI"): newest_first(40)}, answer_at_most=3)
    await pages_of(fake, groups={"g": ["cs.AI"]})
    assert [start for _, start in fake.seen] == [0, 3, 6, 9, 12]  # never 5, 10


async def test_available_is_the_total_the_feed_reports(small_pages: None) -> None:
    fake = FakeArxiv({search("cs.AI"): newest_first(40)})
    pages = await pages_of(fake, groups={"g": ["cs.AI"]})
    assert {p.available for p in pages} == {40}


async def test_validators_use_the_cache_key_and_only_when_the_answer_has_some() -> None:
    plain = FakeArxiv({search("cs.AI"): newest_first(2)})
    assert (await pages_of(plain, groups={"g": ["cs.AI"]}))[0].validators == ()

    def with_etag(request: httpx.Request) -> httpx.Response:
        answer = plain(request)
        return httpx.Response(
            200,
            content=answer.content,
            headers={"ETag": '"abc"', "Last-Modified": "Mon, 30 Nov 2026 10:00:00 GMT"},
        )

    pages, error = await drain(make_fetcher(with_etag), groups={"g": ["cs.AI"]})
    assert error is None
    (url, etag, modified) = pages[0].validators[0]
    assert url.startswith("https://export.arxiv.org/api/query?search_query=cat%3Acs.AI")
    assert (etag, modified) == ('"abc"', "Mon, 30 Nov 2026 10:00:00 GMT")


async def test_requests_are_never_conditional() -> None:
    # A 304 on the first page of a listing would hide the pages behind it from a run that was
    # cut short earlier: no request asks for one.
    fake = FakeArxiv({search("cs.AI"): newest_first(2)})
    await pages_of(fake, groups={"g": ["cs.AI"]})
    assert all("if-none-match" not in r.headers for r in fake.requests)


# --- a group that fails ----------------------------------------------------------------------


async def test_failure_in_the_second_group_keeps_the_first_groups_cursor(small_pages: None) -> None:
    universe = {search(c): newest_first(8, spacing_h=6) for c in ("cs.AI", "cs.LG", "eess.SP")}
    fake = FakeArxiv(universe, broken={search("cs.LG"): 500})
    kept = hours_ago(30).isoformat()
    pages, error = await drain(make_fetcher(fake), cursor={"groups": {"g2": kept}})
    assert error is None  # g1 and g3 went on, so the run is not a failure of every group
    newest = newest_first(8, spacing_h=6)[0].isoformat()
    cursors = [p.cursor for p in pages if p.cursor is not None]
    assert [c["groups"] for c in cursors] == [
        {"g1": newest, "g2": kept},
        {"g1": newest, "g2": kept, "g3": newest},  # g2's entry is what it was
    ]
    (warned,) = [p for p in pages if p.warnings]
    assert warned.warnings[0].startswith("group g2: HTTP 500")
    assert not warned.records and warned.cursor is None and warned.validators == ()
    # The warning page carries the resume of the group that follows.
    assert warned.resume is not None and warned.resume["group"] == "g3"


async def test_a_failure_half_way_through_a_group_leaves_its_cursor_alone(
    small_pages: None,
) -> None:
    class Flaky(FakeArxiv):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if (
                int(request.url.params["start"]) >= 10
                and "cs.AI" in request.url.params["search_query"]
            ):
                self.requests.append(request)
                return httpx.Response(503)
            return super().__call__(request)

    fake = Flaky({search(c): newest_first(30, spacing_h=6) for c in ("cs.AI", "cs.LG", "eess.SP")})
    pages, error = await drain(
        make_fetcher(fake), cursor={"groups": {"g1": hours_ago(10).isoformat()}}
    )
    assert error is None
    assert [p.cursor["groups"].keys() for p in pages if p.cursor is not None] == [
        {"g1", "g2"},
        {"g1", "g2", "g3"},
    ]
    assert all(p.cursor["groups"]["g1"] == hours_ago(10).isoformat() for p in pages if p.cursor)
    assert len([p for p in pages if p.records]) >= 4  # g1's first two pages were not thrown away


async def test_every_group_failing_raises_source_error_after_the_warning_pages() -> None:
    fake = FakeArxiv(
        {}, broken={search("cs.AI"): 500, search("cs.LG"): 503, search("eess.SP"): 500}
    )
    pages, error = await drain(make_fetcher(fake))
    assert isinstance(error, SourceError)
    assert "every partition failed: g1, g2, g3" in str(error)
    assert len(pages) == 3 and all(len(p.warnings) == 1 for p in pages)
    assert [p.resume is None for p in pages] == [False, False, True]
    assert all(p.cursor is None for p in pages)


async def test_budget_exhausted_is_never_a_warning(small_pages: None) -> None:
    universe = {search("cs.AI"): newest_first(8, spacing_h=6), search("cs.LG"): newest_first(8)}

    class Limited(FakeArxiv):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if "cs.LG" in request.url.params["search_query"]:
                return httpx.Response(429, headers={"Retry-After": "600"})
            return super().__call__(request)

    pages, error = await drain(
        make_fetcher(Limited(universe)), groups={"g1": ["cs.AI"], "g2": ["cs.LG"]}
    )
    assert isinstance(error, BudgetExhaustedError)
    assert error.retry_in_s == 600
    assert [p.warnings for p in pages] == [(), ()]  # g1's pages came first; no warning page
    assert pages[-1].cursor is not None  # g1 was complete and stored its cursor


async def test_a_429_in_the_second_group_defers_the_run_and_keeps_what_was_stored(
    source_db: Database, small_pages: None, tmp_path: Path
) -> None:
    universe = {search("cs.AI"): newest_first(8, spacing_h=6), search("cs.LG"): newest_first(8)}
    fake = FakeArxiv(universe)

    def answer(request: httpx.Request) -> httpx.Response:
        if "cs.LG" in request.url.params["search_query"]:
            return httpx.Response(429)  # no Retry-After: left alone for 900 s
        return fake(request)

    with source_db.write() as s:
        s.scalars(select(Source)).one().config = {"groups": {"g1": ["cs.AI"], "g2": ["cs.LG"]}}
    pages, error = await drain(make_fetcher(answer), groups={"g1": ["cs.AI"], "g2": ["cs.LG"]})
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 900
    assert [p.warnings for p in pages] == [(), ()]  # no warning page for g2
    # The page in hand when the host said 429 is the last page of g1, with its cursor and
    # the resume that names g2.
    assert pages[-1].cursor == {"groups": {"g1": newest_first(8, spacing_h=6)[0].isoformat()}}
    assert pages[-1].resume is not None and pages[-1].resume["group"] == "g2"

    fetcher = make_fetcher(answer)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater) as deferred:
        await intake.run_source(source_db, fetcher, settings, "arxiv", clock=lambda: NOW)
    assert deferred.value.delay_s == 900
    row = stored(source_db, Source)[0]
    assert set(row.cursor["groups"]) == {"g1"}
    assert row.resume is not None and (row.resume["group"], row.resume["start"]) == ("g2", 0)
    assert stored(source_db, SourceRun)[0].outcome == "partial"
    await fetcher.aclose()


async def test_a_page_that_is_not_the_feed_is_a_warning_for_its_group(small_pages: None) -> None:
    fake = FakeArxiv({search("cs.AI"): newest_first(3), search("cs.LG"): newest_first(3)})

    def answer(request: httpx.Request) -> httpx.Response:
        if "cs.AI" in request.url.params["search_query"]:
            return httpx.Response(200, content=b"<html>maintenance</html>")
        return fake(request)

    pages, error = await drain(make_fetcher(answer), groups={"g1": ["cs.AI"], "g2": ["cs.LG"]})
    assert error is None
    assert "group g1" in pages[0].warnings[0] and "totalResults" in pages[0].warnings[0]
    assert pages[1].records and pages[1].cursor is not None


# --- end to end through run_source -------------------------------------------------------------


@pytest.fixture
def source_db(db: Database) -> Database:
    with db.write() as s:
        s.add(
            Source(
                key="arxiv",
                name="arXiv",
                role="technology",
                connector="arxiv",
                config={"groups": GROUPS},
                state="active",
                interval_s=43200,
                created_at=NOW,
                hosts=["export.arxiv.org", "arxiv.org"],
            )
        )
    return db


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows = list(s.scalars(select(model)))
        s.expunge_all()
        return rows


async def test_a_run_stores_every_paper_and_a_second_run_stores_nothing_again(
    source_db: Database, small_pages: None, tmp_path: Path
) -> None:
    universe = {search(c): newest_first(8, spacing_h=6) for c in ("cs.AI", "cs.LG", "eess.SP")}
    fake = FakeArxiv(universe)
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(source_db, fetcher, settings, "arxiv", clock=lambda: NOW)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 6, 24)
    assert run.available == 8
    row = stored(source_db, Source)[0]
    assert row.resume is None
    newest = newest_first(8, spacing_h=6)[0].isoformat()
    assert row.cursor == {"groups": {"g1": newest, "g2": newest, "g3": newest}}
    assert len(stored(source_db, Item)) == 24
    assert {i.external_id for i in stored(source_db, ItemSource)} == {
        i for q in universe for i in fake.ids(q)
    }

    again = await intake.run_source(source_db, fetcher, settings, "arxiv", clock=lambda: NOW)
    assert (again.outcome, again.items_new, again.items_seen_again) == ("ok", 0, 0)
    assert len(stored(source_db, Item)) == 24
    assert {k for (k,) in [(o.kind,) for o in stored(source_db, Observation)]} == {"categories"}
    assert len(stored(source_db, Observation)) == 24  # the same categories again: no new row
    await fetcher.aclose()


async def test_a_run_cut_by_the_page_cap_goes_on_from_its_resume(
    source_db: Database, small_pages: None, tmp_path: Path
) -> None:
    universe = {search(c): newest_first(8, spacing_h=6) for c in ("cs.AI", "cs.LG", "eess.SP")}
    fake = FakeArxiv(universe)
    fetcher = make_fetcher(fake)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater):
        await intake.run_source(
            source_db, fetcher, settings, "arxiv", clock=lambda: NOW, max_pages=3
        )
    row = stored(source_db, Source)[0]
    assert row.resume is not None and (row.resume["group"], row.resume["start"]) == ("g2", 5)
    assert set(row.cursor["groups"]) == {"g1"}
    fake.seen.clear()
    run = await intake.run_source(source_db, fetcher, settings, "arxiv", clock=lambda: NOW)
    assert run.outcome == "ok" and run.pages == 3
    assert fake.seen[0] == (search("cs.LG"), 5)  # not g1 again, and not g2 from the top
    assert len(stored(source_db, Item)) == 24
    await fetcher.aclose()


async def test_a_paper_that_cannot_be_read_is_kept_whole_and_shown(
    source_db: Database, tmp_path: Path
) -> None:
    page = (
        fixture("arxiv_page.atom")
        .replace(b"256910", b"3")  # the whole list is the three entries
        .replace(b"<published>2026-11-27T18:59:52Z</published>", b"<published>soon</published>")
    )
    fetcher = make_fetcher(lambda request: httpx.Response(200, content=page))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with source_db.write() as s:
        row = s.scalars(select(Source)).one()
        row.config = {"groups": {"g1": ["cs.AI"]}}
    run = await intake.run_source(
        source_db, fetcher, settings, "arxiv", clock=lambda: datetime(2026, 11, 30, tzinfo=UTC)
    )
    assert (run.outcome, run.rejected, run.items_new) == ("partial", 1, 2)
    assert "1 rows rejected" in (run.error or "")
    (kept,) = stored(source_db, RejectedRecord)
    assert "published" in kept.reason
    await fetcher.aclose()


async def test_links_and_ids_reach_the_store(source_db: Database, tmp_path: Path) -> None:
    page = (
        fixture("arxiv_page.atom")
        .replace(b"256910", b"3")
        .replace(
            b"We present MultiVerse,",
            b"We present MultiVerse (see arXiv:2501.01234 and github.com/acme/widget),",
        )
    )
    fetcher = make_fetcher(lambda request: httpx.Response(200, content=page))
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with source_db.write() as s:
        s.scalars(select(Source)).one().config = {"groups": {"g1": ["cs.AI"]}}
    await intake.run_source(
        source_db, fetcher, settings, "arxiv", clock=lambda: datetime(2026, 11, 30, tzinfo=UTC)
    )
    links = {(link.rel, link.dst_scheme, link.dst_value) for link in stored(source_db, Link)}
    assert links == {("mentions", "arxiv", "2501.01234"), ("mentions", "github", "acme/widget")}
    ids = {(i.scheme, i.value) for i in stored(source_db, ItemId)}
    assert ("arxiv", "2611.37957") in ids and ("url", "https://arxiv.org/abs/2611.37957") in ids
    await fetcher.aclose()
