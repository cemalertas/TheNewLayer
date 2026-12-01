"""RSS scraper tests — fully offline via httpx.MockTransport."""

from datetime import UTC, datetime

import pytest

from tests.scrapers.conftest import MockSource, load_fixture, make_transport
from tnl.scrapers.rss_scraper import RSSscraper, _entry_author

FEED_URL = "https://example.com/feed.xml"


def rss_source(**overrides) -> MockSource:
    defaults = dict(
        id=100,
        name="Example RSS",
        url="https://example.com/",
        feed_url=FEED_URL,
        scrape_method="rss",
    )
    defaults.update(overrides)
    return MockSource(**defaults)


def scraper_with(routes: dict, **source_overrides) -> RSSscraper:
    return RSSscraper(rss_source(**source_overrides), transport=make_transport(routes))


# ══════════════════════════════════════════════════════════════════
# Phase 1: feed parsing
# ══════════════════════════════════════════════════════════════════


class TestFeedParsing:
    async def test_parses_all_valid_entries(self):
        scraper = scraper_with(
            {FEED_URL: (load_fixture("rss_full.xml"), "application/rss+xml")},
            fetch_full_content=False,
        )
        articles = await scraper.run()

        # 5 items: 1 valid + 1 relative + 1 duplicate + 1 no-title + 1 no-link
        assert len(articles) == 2
        assert articles[0].title == "First & Foremost Article"
        assert articles[0].url == "https://example.com/articles/first"

    async def test_all_fields_extracted(self):
        scraper = scraper_with({FEED_URL: load_fixture("rss_full.xml")}, fetch_full_content=False)
        first = (await scraper.run())[0]

        assert first.source_id == "100"
        assert first.author == "Jane Doe"
        assert first.published_at == datetime(2026, 2, 28, 15, 9, 3, tzinfo=UTC)
        assert first.summary == "A short summary of the first article."
        assert "full body of the first article" in first.content

    async def test_content_and_summary_are_plain_text(self):
        scraper = scraper_with({FEED_URL: load_fixture("rss_full.xml")}, fetch_full_content=False)
        first = (await scraper.run())[0]

        for value in (first.content, first.summary, first.title):
            assert "<" not in value, f"HTML leaked into: {value!r}"

    async def test_relative_links_resolved_against_feed_link(self):
        scraper = scraper_with({FEED_URL: load_fixture("rss_full.xml")}, fetch_full_content=False)
        articles = await scraper.run()
        assert articles[1].url == "https://example.com/articles/relative"

    async def test_duplicate_urls_deduplicated(self):
        scraper = scraper_with({FEED_URL: load_fixture("rss_full.xml")}, fetch_full_content=False)
        urls = [a.url for a in await scraper.run()]
        assert len(urls) == len(set(urls))

    async def test_atom_feed_supported(self):
        feed_url = "https://example.org/atom.xml"
        scraper = RSSscraper(
            rss_source(feed_url=feed_url, url="https://example.org/"),
            transport=make_transport({feed_url: load_fixture("atom_feed.xml")}),
        )
        articles = await scraper.run()

        assert len(articles) == 1
        entry = articles[0]
        assert entry.title == "Atom Entry One"
        assert entry.url == "https://example.org/entries/one"
        assert "Alice Smith" in entry.author
        assert entry.published_at is not None
        assert "Full Atom body content" in entry.content
        assert "<em>" not in entry.content

    async def test_malformed_feed_raises_value_error(self):
        scraper = scraper_with({FEED_URL: load_fixture("rss_malformed.xml")})
        with pytest.raises(ValueError, match="Feed parse error"):
            await scraper.run()

    async def test_bozo_feed_with_entries_still_parses(self):
        scraper = scraper_with(
            {FEED_URL: load_fixture("rss_bozo_with_entries.xml")},
            fetch_full_content=False,
        )
        articles = await scraper.run()
        assert any(a.title == "Survivor Article" for a in articles)

    async def test_http_error_propagates(self):
        scraper = scraper_with({FEED_URL: 503})
        with pytest.raises(Exception):
            await scraper.run()

    async def test_max_entries_cap(self):
        items = "".join(
            f"<item><title>Article {i}</title><link>https://example.com/a/{i}</link></item>"
            for i in range(80)
        )
        xml = (
            "<?xml version='1.0'?><rss version='2.0'><channel>"
            f"<title>Big</title><link>https://example.com/</link>{items}"
            "</channel></rss>"
        )
        scraper = scraper_with({FEED_URL: xml}, fetch_full_content=False)
        articles = await scraper.run()
        assert len(articles) == RSSscraper.MAX_ENTRIES

    async def test_falls_back_to_source_url_when_no_feed_url(self):
        source = rss_source(feed_url="", fetch_full_content=False)
        scraper = RSSscraper(
            source,
            transport=make_transport({source.url: load_fixture("rss_full.xml")}),
        )
        assert len(await scraper.run()) == 2


# ══════════════════════════════════════════════════════════════════
# Phase 2: full-content enrichment
# ══════════════════════════════════════════════════════════════════


class TestFullContentEnrichment:
    async def test_short_entries_get_full_body_from_page(self):
        scraper = scraper_with(
            {
                FEED_URL: load_fixture("rss_summary_only.xml"),
                "https://example.com/articles/first": load_fixture("article_page.html"),
            }
        )
        articles = await scraper.run()
        first = articles[0]

        assert "opening paragraph of the first article" in first.content
        assert len(first.content) > 300
        # Noise from the article page must not leak in
        assert "Subscribe to our newsletter" not in first.content
        assert "Great article, thanks" not in first.content

    async def test_fetch_failure_keeps_feed_stub(self):
        scraper = scraper_with(
            {
                FEED_URL: load_fixture("rss_summary_only.xml"),
                # /articles/broken deliberately missing → 404
            }
        )
        articles = await scraper.run()
        broken = next(a for a in articles if a.url.endswith("/broken"))
        assert broken.content == "Teaser for an article whose page 404s."

    async def test_non_html_responses_skipped(self):
        scraper = scraper_with(
            {
                FEED_URL: load_fixture("rss_summary_only.xml"),
                "https://example.com/articles/paper.pdf": (
                    b"%PDF-1.4 fake pdf bytes",
                    "application/pdf",
                ),
            }
        )
        articles = await scraper.run()
        pdf = next(a for a in articles if a.url.endswith(".pdf"))
        assert pdf.content == "Teaser for a PDF link that cannot be enriched."

    async def test_enrichment_disabled_per_source(self):
        scraper = scraper_with(
            {
                FEED_URL: load_fixture("rss_summary_only.xml"),
                "https://example.com/articles/first": load_fixture("article_page.html"),
            },
            fetch_full_content=False,
        )
        first = (await scraper.run())[0]
        assert first.content == "Just a teaser for article one."

    async def test_long_feed_content_not_refetched(self):
        fetched_pages = []

        def routes_with_tracking():
            import httpx

            def handler(request):
                url = str(request.url)
                if url == FEED_URL:
                    return httpx.Response(
                        200,
                        content=load_fixture("rss_full.xml"),
                        headers={"Content-Type": "application/rss+xml"},
                    )
                fetched_pages.append(url)
                return httpx.Response(404)

            return httpx.MockTransport(handler)

        scraper = RSSscraper(rss_source(), transport=routes_with_tracking())
        await scraper.run()

        # Entry 1 carries >500 chars in the feed → must not be re-fetched
        assert "https://example.com/articles/first" not in fetched_pages

    async def test_enrichment_fills_missing_metadata(self):
        scraper = scraper_with(
            {
                FEED_URL: load_fixture("rss_summary_only.xml"),
                "https://example.com/articles/first": load_fixture("article_page.html"),
            }
        )
        first = (await scraper.run())[0]
        assert first.author == "Jane Doe"  # from the article page meta
        # Feed-provided fields are never overwritten by page metadata
        assert first.summary == "Just a teaser for article one."


# ══════════════════════════════════════════════════════════════════
# _entry_author unit tests (feed-shape variants)
# ══════════════════════════════════════════════════════════════════


class TestEntryAuthor:
    def test_plain_author_field(self):
        assert _entry_author({"author": "Jane Doe"}) == "Jane Doe"

    def test_authors_list_joined(self):
        entry = {"authors": [{"name": "Alice"}, {"name": "Bob"}]}
        assert _entry_author(entry) == "Alice, Bob"

    def test_dc_creator_fallback(self):
        assert _entry_author({"dc_creator": "Carol"}) == "Carol"

    def test_missing_author_is_none(self):
        assert _entry_author({}) is None
        assert _entry_author({"author": "   "}) is None
