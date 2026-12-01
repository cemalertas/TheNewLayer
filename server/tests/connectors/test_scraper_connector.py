"""The scraper connector and the two ported scrapers as it uses them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from tests.conftest import NOW
from tests.scrapers.conftest import MockSource, load_fixture
from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.connectors.base import SourceError
from tnl.connectors.scraper import ScraperConnector, to_record
from tnl.fetch.client import BudgetExhaustedError, Fetcher, HostPolicy
from tnl.ingest import Page
from tnl.scrapers import get_scraper
from tnl.scrapers.html_scraper import HTMLScraper
from tnl.scrapers.rss_scraper import RSSscraper

FEED = "https://example.com/feed.xml"
CONFIG: dict[str, Any] = {
    "scrape_method": "rss",
    "url": "https://example.com/",
    "feed_url": FEED,
    "fetch_full_content": False,
}


def make_fetcher(
    handler: Callable[[httpx.Request], httpx.Response], policy: HostPolicy | None = None
) -> Fetcher:
    async def no_sleep(_: float) -> None:
        return None

    return Fetcher(
        transport=httpx.MockTransport(handler),
        policies={"example.com": policy or HostPolicy(0.0)},
        retries=0,
        sleep=no_sleep,
    )


def serving(body: bytes, status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body, headers={"Content-Type": "application/xml"})

    return handler


async def run(
    handler: Callable[[httpx.Request], httpx.Response],
    config: dict[str, Any] | None = None,
    policy: HostPolicy | None = None,
) -> list[Page]:
    fetcher = make_fetcher(handler, policy)
    try:
        return [
            page
            async for page in ScraperConnector().pages(
                config=config or CONFIG,
                cursor=None,
                resume=None,
                fetcher=fetcher,
                now=NOW,
                settings=Settings(),
            )
        ]
    finally:
        await fetcher.aclose()


def feed_of(*items: str) -> bytes:
    return (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
        "<link>https://example.com/</link>"
        + "".join(f"<item>{item}</item>" for item in items)
        + "</channel></rss>"
    ).encode()


def test_connector_is_registered_as_a_snapshot_source() -> None:
    assert CONNECTORS["scraper"].snapshot is True


async def test_no_request_names_the_project() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        url = str(request.url)
        if url.endswith("feed.xml"):
            return httpx.Response(200, content=load_fixture("rss_summary_only.xml"))
        if url.endswith("/blog"):
            return httpx.Response(200, content=load_fixture("listing_page.html"))
        return httpx.Response(200, content=load_fixture("article_page.html"))

    transport = httpx.MockTransport(handler)
    rss = RSSscraper(MockSource(feed_url=FEED), transport=transport)
    html = HTMLScraper(
        MockSource(
            url="https://example.com/blog", article_selector="article.card", scrape_method="html"
        ),
        transport=transport,
    )
    html.request_delay = 0
    assert await rss.scrape()
    after_feed = len(seen)
    assert after_feed > 1  # the feed and the pages of its stubs
    assert await html.scrape()
    assert len(seen) > after_feed + 1  # the listing and its articles
    for request in seen:
        assert request.headers["User-Agent"] == "tnl/0.1", request.url


async def test_scraper_uses_a_given_client_and_leaves_it_open() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=load_fixture("rss_full.xml"))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), headers={"User-Agent": "given"}
    ) as client:
        scraper = get_scraper(MockSource(feed_url=FEED, fetch_full_content=False), client=client)
        scraper.transport = httpx.MockTransport(lambda request: httpx.Response(500))  # unused
        assert len(await scraper.scrape()) == 2
        assert not client.is_closed
        assert [r.headers["User-Agent"] for r in seen] == ["given"]
        assert isinstance(get_scraper(MockSource(scrape_method="html"), client=client), HTMLScraper)


def test_playwright_is_not_part_of_this_build() -> None:
    with pytest.raises(ValueError, match="playwright scraper is not part of this build"):
        get_scraper(MockSource(scrape_method="playwright"))


async def test_scraper_connector_maps_articles_to_records() -> None:
    [page] = await run(serving(load_fixture("rss_full.xml")))
    assert page.cursor is None and page.resume is None
    assert [r.external_id for r in page.records] == [
        "https://example.com/articles/first",
        "https://example.com/articles/relative",
    ]
    first = page.records[0]
    assert first.kind == "article"
    assert first.url == first.external_id
    assert first.ids == (("url", "https://example.com/articles/first"),)
    assert first.title == "First & Foremost Article"
    assert first.authors == ("Jane Doe",)
    assert first.published_at is not None
    assert first.published_at.isoformat() == "2026-02-28T15:09:03+00:00"
    assert "full body of the first article" in first.body
    assert first.raw is not None and first.raw["url"] == first.url
    assert page.records[1].authors == ()


async def test_article_mentioning_an_arxiv_id_gets_a_link() -> None:
    body = feed_of(
        "<title>New work, arXiv:2601.01234</title><link>https://example.com/a?utm_source=x</link>"
        "<description>See also doi 10.1000/xyz123 for details.</description>"
    )
    [page] = await run(serving(body))
    [record] = page.records
    assert record.external_id == "https://example.com/a"  # the tracking parameter is dropped
    assert ("mentions", "arxiv", "2601.01234") in record.links
    assert ("mentions", "doi", "10.1000/xyz123") in record.links


def test_a_row_without_an_http_address_is_refused() -> None:
    with pytest.raises(ValueError, match="not an http"):
        to_record({"url": "ftp://example.com/x", "title": "t"})


@pytest.mark.parametrize(
    ("body", "status", "text"),
    [
        (b"This is not XML at all.", 200, "ValueError"),
        (b"", 500, "HTTP 500"),
        (b"", 202, "HTTP 202"),
        (feed_of(), 200, "no article"),
    ],
)
async def test_scraper_errors_become_source_errors(body: bytes, status: int, text: str) -> None:
    with pytest.raises(SourceError, match=text):
        await run(serving(body, status))


async def test_a_missing_address_is_a_source_error() -> None:
    with pytest.raises(SourceError, match="url is missing"):
        await run(serving(b""), {"scrape_method": "rss"})


async def test_an_unknown_method_is_a_source_error() -> None:
    with pytest.raises(SourceError, match="Unknown scrape_method"):
        await run(serving(b""), {**CONFIG, "scrape_method": "carrier-pigeon"})


async def test_a_transport_error_is_a_source_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(SourceError, match="ConnectError"):
        await run(handler)


async def test_budget_exhaustion_passes_through() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if (
            request.url.path == "/feed.xml"
        ):  # the redirect costs the second request of a budget of 1
            return httpx.Response(302, headers={"Location": "https://example.com/other.xml"})
        return httpx.Response(200, content=load_fixture("rss_full.xml"))

    with pytest.raises(BudgetExhaustedError):
        await run(handler, policy=HostPolicy(0.0, hourly_budget=1))
