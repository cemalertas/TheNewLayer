"""HTML scraper tests — fully offline via httpx.MockTransport."""

from datetime import datetime, timezone

import pytest

from app.scrapers.html_scraper import HTMLScraper
from tests.conftest import MockSource, load_fixture, make_transport

LISTING_URL = "https://example.com/blog"


def html_source(**overrides) -> MockSource:
    defaults = dict(
        id=200,
        name="Example Blog",
        url=LISTING_URL,
        article_selector="article.card",
        scrape_method="html",
    )
    defaults.update(overrides)
    return MockSource(**defaults)


def scraper_with(routes: dict, **source_overrides) -> HTMLScraper:
    scraper = HTMLScraper(
        html_source(**source_overrides), transport=make_transport(routes)
    )
    scraper.request_delay = 0  # no politeness sleeps in tests
    return scraper


FULL_ROUTES = {
    LISTING_URL: load_fixture("listing_page.html"),
    "https://example.com/articles/first": load_fixture("article_page.html"),
    "https://example.com/articles/second": load_fixture("article_minimal.html"),
}


# ══════════════════════════════════════════════════════════════════
# Phase 1: discovery
# ══════════════════════════════════════════════════════════════════

class TestDiscovery:
    async def test_discovers_only_real_article_links(self):
        articles = await scraper_with(FULL_ROUTES).run()

        # anchors (#top), mailto:, javascript:, duplicate URLs and
        # link-less cards must all be filtered out
        assert [a.url for a in articles] == [
            "https://example.com/articles/first",
            "https://example.com/articles/second",
        ]

    async def test_fragment_only_duplicates_removed(self):
        articles = await scraper_with(FULL_ROUTES).run()
        # /articles/first#comments must collapse into /articles/first
        assert sum(a.url.endswith("/articles/first") for a in articles) == 1

    async def test_card_metadata_extracted(self):
        articles = await scraper_with(FULL_ROUTES).run()
        first = articles[0]
        assert first.author == "Jane Doe"
        assert first.published_at == datetime(
            2026, 2, 28, 15, 9, 3, tzinfo=timezone.utc
        )
        assert first.source_id == "200"

    async def test_selector_matching_anchors_directly(self):
        """Regression: selectors like 'a.story-link' used to find no link
        because the code only looked for an <a> *inside* the element."""
        routes = dict(FULL_ROUTES)
        routes[LISTING_URL] = load_fixture("listing_anchors.html")
        articles = await scraper_with(routes, article_selector="a.story-link").run()

        assert [a.url for a in articles] == [
            "https://example.com/articles/first",
            "https://example.com/articles/second",
        ]
        # Phase 2 upgrades the link text to the richer og:title
        assert articles[0].title == "First Article: The Complete Story"

    async def test_no_matches_returns_empty_list(self):
        articles = await scraper_with(
            FULL_ROUTES, article_selector=".does-not-exist"
        ).run()
        assert articles == []

    async def test_listing_http_error_propagates(self):
        scraper = scraper_with({LISTING_URL: 500})
        with pytest.raises(Exception):
            await scraper.run()

    async def test_max_articles_cap(self):
        cards = "".join(
            f"<article class='card'><a href='/a/{i}'>Article number {i}</a></article>"
            for i in range(80)
        )
        routes = {LISTING_URL: f"<html><body>{cards}</body></html>"}
        scraper = scraper_with(routes)
        scraper.max_articles = 10
        articles = await scraper.run()
        assert len(articles) == 10


# ══════════════════════════════════════════════════════════════════
# Phase 2: full content
# ══════════════════════════════════════════════════════════════════

class TestFullContent:
    async def test_body_replaces_listing_snippet(self):
        first = (await scraper_with(FULL_ROUTES).run())[0]
        assert "opening paragraph of the first article" in first.content
        assert "memorable quotation" in first.content

    async def test_noise_stripped_from_body(self):
        first = (await scraper_with(FULL_ROUTES).run())[0]
        assert "Subscribe to our newsletter" not in first.content
        assert "console.log" not in first.content
        assert "Great article, thanks" not in first.content   # comments block
        assert "Related posts" not in first.content           # sidebar

    async def test_page_metadata_upgrades_stub(self):
        first = (await scraper_with(FULL_ROUTES).run())[0]
        assert first.title == "First Article: The Complete Story"  # og:title
        assert first.summary == (
            "The definitive long-form write-up of the first article's subject."
        )

    async def test_fallback_extraction_without_meta_tags(self):
        second = (await scraper_with(FULL_ROUTES).run())[1]
        assert second.title == "Second Article In Its Long Form"   # <h1>
        assert second.author == "Written by John Roe"              # .byline
        assert second.published_at is not None                     # <time>
        assert "auto-detection fallback chain" in second.content   # <main>

    async def test_custom_content_selector_honored(self):
        first = (
            await scraper_with(FULL_ROUTES, content_selector=".post-content").run()
        )[0]
        assert "opening paragraph of the first article" in first.content

    async def test_detail_fetch_failure_keeps_listing_stub(self):
        routes = {
            LISTING_URL: load_fixture("listing_page.html"),
            "https://example.com/articles/first": load_fixture("article_page.html"),
            # /articles/second missing → 404 raises inside phase 2
        }
        articles = await scraper_with(routes).run()

        assert len(articles) == 2  # failure must not drop the article
        second = articles[1]
        assert second.title == "Second Article"
        assert "Teaser for the second article" in second.content

    async def test_non_html_detail_keeps_snippet(self):
        routes = dict(FULL_ROUTES)
        routes["https://example.com/articles/second"] = (
            b"%PDF-1.4", "application/pdf",
        )
        second = (await scraper_with(routes).run())[1]
        assert "Teaser for the second article" in second.content
