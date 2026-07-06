"""
Playwright scraper tests.

These need the `playwright` package plus a Chromium install
(`playwright install chromium`). They are skipped automatically when either
is missing, so the rest of the suite stays runnable everywhere.

Pages are served from tests/fixtures/ by a local HTTP server — no external
network access.
"""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

playwright_api = pytest.importorskip(
    "playwright.async_api", reason="playwright is not installed"
)

from app.scrapers.playwright_scraper import PlaywrightScraper  # noqa: E402
from tests.conftest import FIXTURES_DIR, MockSource  # noqa: E402

pytestmark = pytest.mark.playwright


def _chromium_available() -> bool:
    import asyncio

    async def probe() -> bool:
        try:
            async with playwright_api.async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                await browser.close()
            return True
        except Exception:
            return False

    return asyncio.run(probe())


CHROMIUM_OK = _chromium_available()
needs_chromium = pytest.mark.skipif(
    not CHROMIUM_OK, reason="Chromium not installed (run: playwright install chromium)"
)


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # silence request logging
        pass


@pytest.fixture(scope="module")
def fixture_server():
    """Serve tests/fixtures/ on an ephemeral localhost port."""
    handler = partial(_QuietHandler, directory=str(FIXTURES_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    thread.join(timeout=5)


def pw_source(base_url: str, **overrides) -> MockSource:
    defaults = dict(
        id=300,
        name="Playwright Source",
        url=f"{base_url}/listing_playwright.html",
        article_selector="article.card",
        scrape_method="playwright",
    )
    defaults.update(overrides)
    return MockSource(**defaults)


def make_scraper(base_url: str, **overrides) -> PlaywrightScraper:
    scraper = PlaywrightScraper(pw_source(base_url, **overrides))
    scraper.request_delay = 0
    return scraper


@needs_chromium
class TestPlaywrightScraper:
    async def test_discovers_and_dedupes_articles(self, fixture_server):
        articles = await make_scraper(fixture_server).run()

        urls = [a.url for a in articles]
        assert len(urls) == len(set(urls)) == 2
        assert urls[0].endswith("article_page.html")
        assert urls[1].endswith("article_minimal.html")

    async def test_full_content_and_metadata(self, fixture_server):
        articles = await make_scraper(fixture_server).run()
        first = articles[0]

        assert first.title == "First Article: The Complete Story"  # og:title
        assert first.author == "Jane Doe"
        assert first.published_at is not None
        assert "opening paragraph of the first article" in first.content
        assert "Subscribe to our newsletter" not in first.content

    async def test_fallbacks_without_meta_tags(self, fixture_server):
        articles = await make_scraper(fixture_server).run()
        second = articles[1]

        assert second.title == "Second Article In Its Long Form"
        assert "auto-detection fallback chain" in second.content

    async def test_missing_selector_returns_empty(self, fixture_server):
        scraper = make_scraper(fixture_server, article_selector=".nope")
        assert await scraper.run() == []
