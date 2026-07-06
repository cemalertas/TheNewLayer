"""
HTML Scraper — two-phase approach:
  Phase 1: Discover article links from the listing/index page
  Phase 2: Follow each link and extract the full article content

Content extraction logic lives in app.scrapers.extraction so it is shared
with the RSS scraper and unit-testable without network access.
"""

import asyncio
import logging
from typing import List, Optional
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from .base import BaseScraper, ScrapedArticle
from . import extraction

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# ── Per-domain rate limiting ───────────────────────────────────────
REQUEST_DELAY_SECONDS = 1.5  # polite delay between requests to the same domain
MAX_ARTICLES_PER_RUN = 50    # safety cap


class HTMLScraper(BaseScraper):
    """
    Two-phase HTML scraper.

    Source DB fields used:
        - source.url             : the listing/index page to discover articles
        - source.article_selector: CSS selector for article cards on the listing
                                   page (may match the <a> elements themselves)
        - source.content_selector: (optional) CSS selector for article body on
                                   detail pages. Falls back to auto-detection.
    """

    def __init__(self, source, transport: Optional[httpx.AsyncBaseTransport] = None):
        super().__init__(source, transport)
        # Instance attributes so tests (and per-source tuning) can override
        self.request_delay = REQUEST_DELAY_SECONDS
        self.max_articles = MAX_ARTICLES_PER_RUN

    async def scrape(self) -> List[ScrapedArticle]:
        async with httpx.AsyncClient(
            timeout=30.0,
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=5, max_keepalive_connections=3),
            transport=self.transport,
        ) as client:
            # ── Phase 1: discover article links from the listing page ──
            article_stubs = await self._discover_articles(client)
            logger.info(
                f"[{self.source.name}] Discovered {len(article_stubs)} article links"
            )

            if not article_stubs:
                return []

            # Cap to prevent runaway scraping
            article_stubs = article_stubs[: self.max_articles]

            # ── Phase 2: fetch full content for each article ───────────
            results: List[ScrapedArticle] = []
            base_domain = urlparse(self.source.url).netloc

            for stub in article_stubs:
                try:
                    full_article = await self._fetch_full_content(client, stub)
                    results.append(full_article)
                except Exception as exc:
                    logger.warning(
                        f"[{self.source.name}] Failed to fetch {stub.url}: {exc}"
                    )
                    # Still keep the stub with whatever content we got from the listing
                    results.append(stub)

                # Rate-limit: be polite to the same domain
                if self.request_delay > 0:
                    target_domain = urlparse(stub.url).netloc
                    if target_domain == base_domain:
                        await asyncio.sleep(self.request_delay)
                    else:
                        await asyncio.sleep(self.request_delay * 0.5)

            return results

    # ──────────────────────────────────────────────────────────────────
    # Phase 1: Discover article URLs from the listing page
    # ──────────────────────────────────────────────────────────────────
    async def _discover_articles(
        self, client: httpx.AsyncClient
    ) -> List[ScrapedArticle]:
        """Parse the listing/index page and return lightweight stubs."""
        response = await client.get(self.source.url)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        elements = soup.select(self.source.article_selector)

        listing_url = urldefrag(str(response.url))[0]
        seen_urls: set[str] = set()
        stubs: List[ScrapedArticle] = []

        for el in elements:
            link_tag = self._find_link(el)
            if not link_tag:
                continue

            raw_href = link_tag["href"].strip()

            # Skip non-article links (anchors, javascript, mailto, etc.)
            if not raw_href or raw_href.startswith(("#", "javascript:", "mailto:")):
                continue

            url = urldefrag(urljoin(self.source.url, raw_href))[0]
            if not url.startswith(("http://", "https://")):
                continue

            # Skip self-links and deduplicate within this run
            if url == listing_url or url in seen_urls:
                continue
            seen_urls.add(url)

            # Title: prefer link text, fall back to card text
            title = link_tag.get_text(strip=True)
            if not title:
                # Try heading tags inside the card
                heading = el.find(["h1", "h2", "h3", "h4"])
                title = heading.get_text(strip=True) if heading else ""
            if not title:
                title = el.get_text(strip=True)[:120]
            if not title:
                continue

            # Snippet from the listing card (not full content yet)
            snippet = el.get_text(separator=" ", strip=True)

            stubs.append(
                ScrapedArticle(
                    url=url,
                    title=title,
                    source_id=str(self.source.id),
                    content=snippet,  # will be replaced in phase 2
                    author=self._extract_author_from_card(el),
                    published_at=self._extract_date_from_card(el),
                )
            )

        return stubs

    @staticmethod
    def _find_link(el: Tag) -> Optional[Tag]:
        """Return the card's link — the element itself if the selector
        matched an <a> directly, otherwise the first <a href> inside it."""
        if el.name == "a" and el.has_attr("href"):
            return el
        return el.find("a", href=True)

    # ──────────────────────────────────────────────────────────────────
    # Phase 2: Fetch full article content from the detail page
    # ──────────────────────────────────────────────────────────────────
    async def _fetch_full_content(
        self, client: httpx.AsyncClient, stub: ScrapedArticle
    ) -> ScrapedArticle:
        """Follow the article URL and extract the full body text."""
        response = await client.get(stub.url)
        response.raise_for_status()

        content_type = response.headers.get("content-type", "")
        if content_type and "html" not in content_type:
            return stub  # PDFs, images, etc. — keep the listing snippet

        soup = BeautifulSoup(response.text, "html.parser")

        # ── Extract title (prefer og:title / <h1> from the page) ──
        page_title = extraction.extract_title(soup)
        if page_title and len(page_title) > len(stub.title):
            stub.title = page_title

        # ── Extract author if not already found ──
        if not stub.author:
            stub.author = extraction.extract_author(soup)

        # ── Extract publish date if not already found ──
        if not stub.published_at:
            stub.published_at = extraction.extract_published_date(soup)

        # ── Extract lead image / embedded video ──
        # (before extract_body — it strips <figure>/<iframe> while cleaning)
        stub.image_url = extraction.extract_image(soup, stub.url)
        stub.video_url = extraction.extract_video(soup, stub.url)

        # ── Extract full article body ──
        content_selector = getattr(self.source, "content_selector", None)
        body_text = extraction.extract_body(soup, content_selector)

        if body_text and len(body_text) > 100:
            stub.content = body_text
        # else: keep the listing snippet as fallback

        # ── Extract summary from meta tags ──
        summary = extraction.extract_meta_description(soup)
        if summary:
            stub.summary = summary

        return stub

    # ──────────────────────────────────────────────────────────────────
    # Card-level helpers (used during Phase 1 discovery)
    # ──────────────────────────────────────────────────────────────────
    @staticmethod
    def _extract_author_from_card(card: Tag) -> Optional[str]:
        """Try common author selectors inside a listing card element."""
        for sel in (".author", ".byline", "[rel='author']", ".writer"):
            el = card.select_one(sel)
            if el:
                text = el.get_text(strip=True)
                if text and len(text) < 100:
                    return text
        return None

    @staticmethod
    def _extract_date_from_card(card: Tag):
        """Try <time datetime> inside the listing card."""
        time_el = card.find("time", datetime=True)
        if time_el:
            return extraction.parse_date(time_el["datetime"])
        return None
