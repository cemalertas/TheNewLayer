"""The Hacker News connector: the front page, one request, one page, no cursor (a snapshot)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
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
from tnl.connectors.hackernews import HackerNewsConnector, parse
from tnl.db import Database
from tnl.db.models import Item, Link, Observation, Source
from tnl.fetch.client import BudgetExhaustedError
from tnl.ids import ids_from_text
from tnl.ingest import Page, RawRecord, store_page
from tnl.registry import load_registry

HOST = "hn.algolia.com"
FRONT_PAGE = "https://hn.algolia.com/api/v1/search"
CREATED = 1796041487  # 2026-11-30T12:24:47Z


def hit(n: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "objectID": str(50000000 + n),
        "title": f"Story {n}",
        "url": f"https://example.org/story/{n}",
        "created_at_i": CREATED + n,
        "points": 100 + n,
        "num_comments": 10 + n,
    }
    row.update(extra)
    return row


def answer(hits: list[Any] | None = None, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"hits": [hit(1), hit(2)] if hits is None else hits, "nbPages": 1}
    body.update(extra)
    return body


@dataclass
class FakeHn:
    body: Any = field(default_factory=answer)
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        content = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return httpx.Response(self.status, content=content, headers=self.headers)


async def pages(fake: FakeHn, **kwargs: Any) -> list[Page]:
    return await pages_of("hackernews", HOST, fake, **kwargs)


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("hn_front_page.json"))
    assert rejected == []
    assert len(records) == 3
    first = records[0]
    assert first.external_id == "50698903"
    assert first.kind == "story"
    assert first.title.startswith("Nvdriver is a clean-room, open-source Rust Linux kernel")
    assert first.body == ""
    assert first.url == "https://news.ycombinator.com/item?id=50698903"
    assert first.published_at == datetime(2026, 11, 30, 12, 24, 47, tzinfo=UTC)
    assert first.ids == (("hn", "50698903"),)
    assert first.links == (
        ("discusses", "github", "quixiai/nvdriver"),
        ("discusses", "url", "https://github.com/QuixiAI/nvdriver"),
    )
    assert [(o.kind, o.value_num, o.only_on_change) for o in first.observations] == [
        ("points", 802.0, True),
        ("comments", 403.0, True),
    ]
    assert first.raw is not None and first.raw["objectID"] == "50698903"
    # The second row has a story_text in HTML: markup and entities are gone from the body.
    second = records[1]
    assert second.body.startswith("See also")
    assert "<a" not in second.body and "&#x2F;" not in second.body
    assert "https://www.theguardian.com/technology/20" in second.body


def test_story_about_an_arxiv_paper_links_to_it() -> None:
    (record,), _ = parse(
        json.dumps(answer([hit(1, url="https://arxiv.org/abs/2611.01234")])).encode()
    )
    assert ("discusses", "arxiv", "2611.01234") in record.links


def test_text_post_without_target_has_no_link() -> None:
    row = hit(1, story_text="<p>Ask HN: what do you use?</p>")
    del row["url"]
    (record,), _ = parse(json.dumps(answer([row])).encode())
    assert record.links == ()
    assert record.body == "Ask HN: what do you use?"
    assert record.url == "https://news.ycombinator.com/item?id=50000001"
    null_target, _ = parse(json.dumps(answer([hit(2, url=None)])).encode())
    assert null_target[0].links == ()


def test_record_url_is_the_hn_item_page() -> None:
    records, _ = parse(json.dumps(answer([hit(7), hit(8)])).encode())
    assert [r.url for r in records] == [
        "https://news.ycombinator.com/item?id=50000007",
        "https://news.ycombinator.com/item?id=50000008",
    ]


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = hit(1, title="Notes on arXiv:2611.05555", story_text="See https://github.com/a/b")
    (record,), _ = parse(json.dumps(answer([row])).encode())
    mentioned = {(s, v) for rel, s, v in record.links if rel == "mentions"}
    assert mentioned == set(ids_from_text("Notes on arXiv:2611.05555\nSee https://github.com/a/b"))
    assert mentioned


def test_title_entities_are_decoded() -> None:
    (record,), _ = parse(json.dumps(answer([hit(1, title="Q&amp;A on C&#x2F;C++")])).encode())
    assert record.title == "Q&A on C/C++"


def test_missing_counts_leave_no_observation() -> None:
    row = hit(1)
    del row["points"]
    row["num_comments"] = None
    (record,), _ = parse(json.dumps(answer([row])).encode())
    assert record.observations == ()


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"<html>maintenance</html>",
        b'{"hits": [',
        b"[]",
        b'{"message": "rate limit"}',
        b'{"hits": {"a": 1}}',
        b'{"hits": null}',
    ],
)
def test_missing_envelope_raises_source_error(payload: bytes) -> None:
    with pytest.raises(SourceError):
        parse(payload)


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows = [hit(1), {"title": "no id", "created_at_i": CREATED}, "text", hit(3, title="  ")]
    records, rejected = parse(json.dumps(answer(rows)).encode())
    assert [r.external_id for r in records] == ["50000001"]
    assert len(rejected) == 3
    assert rejected[0].raw == {"title": "no id", "created_at_i": CREATED}


@pytest.mark.parametrize(
    "change",
    [
        {"objectID": "abc"},
        {"objectID": 12},
        {"created_at_i": None},
        {"created_at_i": "1796041487"},
        {"created_at_i": True},
        {"url": 5},
    ],
)
def test_a_row_with_an_unusable_field_is_rejected(change: dict[str, Any]) -> None:
    records, rejected = parse(json.dumps(answer([hit(1, **change)])).encode())
    assert records == [] and len(rejected) == 1


# --- registry and kind ------------------------------------------------------------------------


def test_the_registry_row_is_valid_and_registered() -> None:
    entry = next(e for e in load_registry() if e.key == "hackernews")
    assert entry.connector == "hackernews" and entry.role == "attention"
    assert entry.interval_s == 3600
    assert HOST in entry.hosts
    assert isinstance(CONNECTORS["hackernews"], HackerNewsConnector)


def test_hn_is_a_snapshot_source() -> None:
    assert HackerNewsConnector.snapshot is True


# --- the request and the page -----------------------------------------------------------------


async def test_the_request_asks_for_the_whole_front_page() -> None:
    fake = FakeHn()
    await pages(fake)
    (request,) = fake.requests
    assert request.url.scheme == "https" and request.url.host == HOST
    assert request.url.path == "/api/v1/search"
    assert dict(request.url.params) == {"tags": "front_page", "hitsPerPage": "100"}
    assert request.headers["user-agent"] == "tnl/0.1"
    assert str(request.url).startswith(FRONT_PAGE)


async def test_one_page_with_no_cursor_and_no_resume() -> None:
    fake = FakeHn()
    (page,) = await pages(fake)
    assert [r.external_id for r in page.records] == ["50000001", "50000002"]
    assert page.cursor is None and page.resume is None
    assert page.available == 2 and page.warnings == ()


async def test_a_cursor_or_resume_from_an_older_version_is_ignored() -> None:
    fake = FakeHn()
    (page,) = await pages(fake, cursor={"date": "2026-11-30"}, resume={"p": 3})
    assert page.cursor is None and page.resume is None
    assert len(fake.requests) == 1


async def test_a_front_page_in_two_answers_is_a_warning_not_a_silent_cut() -> None:
    fake = FakeHn(answer(nbPages=2))
    (page,) = await pages(fake)
    assert len(page.records) == 2 and len(page.warnings) == 1
    assert "2 pages" in page.warnings[0]


async def test_an_empty_front_page_is_an_error_never_an_ok_run() -> None:
    fake = FakeHn(answer([]))
    got, error = await drain("hackernews", HOST, fake)
    assert got == [] and isinstance(error, SourceError)
    assert "front page" in str(error)


async def test_an_answer_without_hits_is_a_source_error() -> None:
    got, error = await drain("hackernews", HOST, FakeHn({"message": "oops"}))
    assert got == [] and isinstance(error, SourceError)


async def test_a_http_error_ends_the_run_with_no_page() -> None:
    got, error = await drain("hackernews", HOST, FakeHn(status=500))
    assert got == [] and error is not None


async def test_validators_use_the_cache_key_and_only_when_the_answer_has_some() -> None:
    (plain,) = await pages(FakeHn())
    assert plain.validators == ()
    fake = FakeHn(headers={"etag": '"abc"', "last-modified": "Mon, 30 Nov 2026 12:00:00 GMT"})
    (page,) = await pages(fake)
    ((url, etag, modified),) = page.validators
    assert url.startswith(FRONT_PAGE) and "hitsPerPage=100" in url
    assert (etag, modified) == ('"abc"', "Mon, 30 Nov 2026 12:00:00 GMT")


async def test_budget_exhausted_passes_through() -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "60"})

    fetcher = make_fetcher(refuse, HOST)
    try:
        with pytest.raises(BudgetExhaustedError):
            async for _ in CONNECTORS["hackernews"].pages(
                config={},
                cursor=None,
                resume=None,
                fetcher=fetcher,
                now=NOW,
                settings=Settings(data_dir=Path(".")),
            ):
                pass
    finally:
        await fetcher.aclose()


# --- end to end through run_source and store_page ---------------------------------------------


@pytest.fixture
def source_db(db: Database) -> Database:
    with db.write() as s:
        s.add(
            Source(
                key="hackernews",
                name="Hacker News",
                role="attention",
                connector="hackernews",
                config={},
                state="active",
                interval_s=3600,
                created_at=NOW,
                hosts=[HOST],
            )
        )
    return db


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows = list(s.scalars(select(model)))
        s.expunge_all()
        return rows


async def run(db: Database, fake: FakeHn, tmp_path: Path) -> Any:
    fetcher = make_fetcher(fake, HOST)
    try:
        return await intake.run_source(
            db,
            fetcher,
            Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db"),
            "hackernews",
            clock=lambda: NOW,
        )
    finally:
        await fetcher.aclose()


async def test_points_are_recorded_once_per_change(source_db: Database, tmp_path: Path) -> None:
    fake = FakeHn(answer([hit(1, points=10, num_comments=2)]))
    first = await run(source_db, fake, tmp_path)
    assert (first.outcome, first.complete, first.items_new) == ("ok", True, 1)
    assert len(stored(source_db, Observation)) == 2  # points and comments

    await run(source_db, fake, tmp_path)  # same numbers: nothing new
    assert len(stored(source_db, Observation)) == 2

    fake.body = answer([hit(1, points=25, num_comments=2)])
    again = await run(source_db, fake, tmp_path)
    assert again.items_new == 0
    points = [o for o in stored(source_db, Observation) if o.kind == "points"]
    assert sorted(o.value_num for o in points) == [10.0, 25.0]
    assert len([o for o in stored(source_db, Observation) if o.kind == "comments"]) == 1
    row = stored(source_db, Source)[0]
    assert row.cursor is None and row.resume is None


async def test_an_empty_front_page_fails_the_run(source_db: Database, tmp_path: Path) -> None:
    with pytest.raises(SourceError):
        await run(source_db, FakeHn(answer([])), tmp_path)
    row = stored(source_db, Source)[0]
    assert row.consecutive_failures == 1
    assert stored(source_db, Item) == []


async def test_link_resolves_to_an_already_stored_item(source_db: Database, tmp_path: Path) -> None:
    with source_db.write() as s:
        arxiv = Source(
            key="arxiv",
            name="arXiv",
            role="technology",
            connector="arxiv",
            config={},
            state="active",
            interval_s=3600,
            created_at=NOW,
            hosts=["export.arxiv.org"],
        )
        s.add(arxiv)
        s.flush()
        paper = RawRecord(
            external_id="2611.01234",
            kind="preprint",
            url="https://arxiv.org/abs/2611.01234",
            title="A paper",
            ids=(("arxiv", "2611.01234"),),
        )
        store_page(s, arxiv, Page(records=[paper]), now=NOW)
    paper_id = stored(source_db, Item)[0].id

    fake = FakeHn(answer([hit(1, url="https://arxiv.org/abs/2611.01234")]))
    await run(source_db, fake, tmp_path)
    links = [link for link in stored(source_db, Link) if link.rel == "discusses"]
    resolved = [
        link for link in links if (link.dst_scheme, link.dst_value) == ("arxiv", "2611.01234")
    ]
    assert [link.dst_item_id for link in resolved] == [paper_id]
