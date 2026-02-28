"""
HTML Scraper — two-phase approach:
  Phase 1: Discover article links from the listing/index page
  Phase 2: Follow each link and extract the full article content

Supports two modes:
  - "listing" (default): scrape a listing page → follow links → get full content
  - "single": scrape a single page directly for its content (when you already have the URL)
"""

import asyncio
import logging
import re
from datetime import datetime
from typing import List, Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Comment, Tag

from .base import BaseScraper, ScrapedArticle

logger = logging.getLogger(__name__)

# ── Default selectors to try when extracting article body ──────────
# Ordered by specificity: the first match wins.
ARTICLE_BODY_SELECTORS = [
    "article .post-content",
    "article .entry-content",
    "article .article-body",
    "article .article-content",
    ".post-content",
    ".entry-content",
    ".article-body",
    ".article-content",
    ".blog-post-content",
    ".prose",
    "[itemprop='articleBody']",
    "article",
    "main",
    "#content",
    ".content",
]

# Tags that never contain useful article text
STRIP_TAGS = {
    "script", "style", "nav", "header", "footer", "aside",
    "form", "button", "iframe", "noscript", "svg", "figure",
    "figcaption", "menu", "dialog",
}

# Common class/id patterns for non-content blocks
NOISE_PATTERNS = re.compile(
    r"(comment|sidebar|widget|related|share|social|newsletter|subscribe|"
    r"promo|advert|popup|modal|cookie|consent|footer|header|nav|menu|"
    r"breadcrumb|pagination|signup|login)",
    re.IGNORECASE,
)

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
        - source.url            : the listing/index page to discover articles
        - source.article_selector: CSS selector to find article cards on the listing page
        - source.content_selector: (optional) CSS selector for article body on detail pages.
                                   Falls back to ARTICLE_BODY_SELECTORS auto-detection.
    """

    async def scrape(self) -> List[ScrapedArticle]:
        async with httpx.AsyncClient(
            timeout=30.0,
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=5, max_keepalive_connections=3),
        ) as client:
            # ── Phase 1: discover article links from the listing page ──
            article_stubs = await self._discover_articles(client)
            logger.info(
                f"[{self.source.name}] Discovered {len(article_stubs)} article links"
            )

            if not article_stubs:
                return []

            # Cap to prevent runaway scraping
            article_stubs = article_stubs[:MAX_ARTICLES_PER_RUN]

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
                target_domain = urlparse(stub.url).netloc
                if target_domain == base_domain:
                    await asyncio.sleep(REQUEST_DELAY_SECONDS)
                else:
                    await asyncio.sleep(REQUEST_DELAY_SECONDS * 0.5)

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

        seen_urls: set[str] = set()
        stubs: List[ScrapedArticle] = []

        for el in elements:
            link_tag = el.find("a", href=True)
            if not link_tag:
                continue

            raw_href = link_tag["href"]
            url = urljoin(self.source.url, raw_href)

            # Deduplicate within this run
            if url in seen_urls:
                continue
            seen_urls.add(url)

            # Skip non-article links (anchors, javascript, mailto, etc.)
            if not url.startswith(("http://", "https://")):
                continue

            # Title: prefer link text, fall back to card text
            title = link_tag.get_text(strip=True)
            if not title:
                # Try heading tags inside the card
                heading = el.find(["h1", "h2", "h3", "h4"])
                title = heading.get_text(strip=True) if heading else ""
            if not title:
                title = el.get_text(strip=True)[:120]

            # Snippet from the listing card (not full content yet)
            snippet = el.get_text(separator=" ", strip=True)

            # Try to extract author from the card
            author = self._extract_meta_from_card(el, "author")

            # Try to extract date from the card
            published_at = self._extract_date_from_card(el)

            stubs.append(
                ScrapedArticle(
                    url=url,
                    title=title,
                    source_id=str(self.source.id),
                    content=snippet,  # will be replaced in phase 2
                    author=author,
                    published_at=published_at,
                )
            )

        return stubs

    # ──────────────────────────────────────────────────────────────────
    # Phase 2: Fetch full article content from the detail page
    # ──────────────────────────────────────────────────────────────────
    async def _fetch_full_content(
        self, client: httpx.AsyncClient, stub: ScrapedArticle
    ) -> ScrapedArticle:
        """Follow the article URL and extract the full body text."""
        response = await client.get(stub.url)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        # ── Extract title (prefer <title> or <h1> from the page) ──
        page_title = self._extract_title(soup)
        if page_title and len(page_title) > len(stub.title):
            stub.title = page_title

        # ── Extract author if not already found ──
        if not stub.author:
            stub.author = self._extract_author(soup)

        # ── Extract publish date if not already found ──
        if not stub.published_at:
            stub.published_at = self._extract_published_date(soup)

        # ── Extract full article body ──
        content_selector = getattr(self.source, "content_selector", None)
        body_text = self._extract_body(soup, content_selector)

        if body_text and len(body_text) > 100:
            stub.content = body_text
        # else: keep the listing snippet as fallback

        # ── Extract summary from meta tags ──
        summary = self._extract_meta_description(soup)
        if summary:
            stub.summary = summary

        return stub

    # ──────────────────────────────────────────────────────────────────
    # Content extraction helpers
    # ──────────────────────────────────────────────────────────────────
    def _extract_body(
        self, soup: BeautifulSoup, content_selector: Optional[str] = None
    ) -> str:
        """
        Find the main article body and return clean text.
        Tries a custom selector first, then falls back to common patterns.
        """
        container = None

        # 1) Try custom selector from the source config
        if content_selector:
            container = soup.select_one(content_selector)

        # 2) Auto-detect using common selectors
        if not container:
            for selector in ARTICLE_BODY_SELECTORS:
                container = soup.select_one(selector)
                if container and len(container.get_text(strip=True)) > 200:
                    break
            else:
                # Last resort: use <body>
                container = soup.find("body")

        if not container:
            return ""

        # Clean the container before extracting text
        self._clean_element(container)

        # Extract text with paragraph separation
        paragraphs = []
        for element in container.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre"]):
            text = element.get_text(separator=" ", strip=True)
            if text and len(text) > 20:  # skip tiny fragments
                paragraphs.append(text)

        # If paragraph-based extraction is too short, fall back to full text
        body = "\n\n".join(paragraphs)
        if len(body) < 200:
            body = container.get_text(separator="\n", strip=True)

        # Final cleanup: collapse excessive whitespace
        body = re.sub(r"\n{3,}", "\n\n", body)
        body = re.sub(r"[ \t]{2,}", " ", body)

        return body.strip()

    def _clean_element(self, element: Tag) -> None:
        """Remove noise elements (nav, ads, comments, etc.) in-place."""
        # Remove HTML comments
        for comment in element.find_all(string=lambda t: isinstance(t, Comment)):
            comment.extract()

        # Remove known non-content tags
        for tag_name in STRIP_TAGS:
            for tag in element.find_all(tag_name):
                tag.decompose()

        # Remove elements whose class or id matches noise patterns
        for tag in element.find_all(True):
            classes = " ".join(tag.get("class", []))
            tag_id = tag.get("id", "")
            if NOISE_PATTERNS.search(classes) or NOISE_PATTERNS.search(tag_id):
                tag.decompose()

    def _extract_title(self, soup: BeautifulSoup) -> Optional[str]:
        """Try og:title → <h1> → <title>."""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            return og["content"].strip()

        h1 = soup.find("h1")
        if h1:
            return h1.get_text(strip=True)

        title_tag = soup.find("title")
        if title_tag:
            # Strip common suffixes like " | Site Name" or " - Site Name"
            raw = title_tag.get_text(strip=True)
            return re.split(r"\s*[|\-–—]\s*", raw)[0].strip()

        return None

    def _extract_author(self, soup: BeautifulSoup) -> Optional[str]:
        """Try meta tags → schema.org → common class names."""
        # Meta tags
        for attr in [
            {"name": "author"},
            {"property": "article:author"},
            {"name": "dc.creator"},
        ]:
            tag = soup.find("meta", attrs=attr)
            if tag and tag.get("content"):
                return tag["content"].strip()

        # Common class patterns
        for selector in [
            "[rel='author']",
            ".author-name",
            ".byline",
            ".post-author",
            "[itemprop='author']",
        ]:
            el = soup.select_one(selector)
            if el:
                text = el.get_text(strip=True)
                if text and len(text) < 100:
                    return text

        return None

    def _extract_published_date(self, soup: BeautifulSoup) -> Optional[datetime]:
        """Try meta tags → <time> → common date patterns."""
        # Meta tags
        for attr in [
            {"property": "article:published_time"},
            {"name": "date"},
            {"name": "dc.date"},
            {"property": "og:article:published_time"},
        ]:
            tag = soup.find("meta", attrs=attr)
            if tag and tag.get("content"):
                return self._parse_date(tag["content"])

        # <time> element
        time_el = soup.find("time", datetime=True)
        if time_el:
            return self._parse_date(time_el["datetime"])

        return None

    def _extract_meta_description(self, soup: BeautifulSoup) -> Optional[str]:
        """Extract summary from meta description or og:description."""
        for attr in [
            {"property": "og:description"},
            {"name": "description"},
            {"name": "twitter:description"},
        ]:
            tag = soup.find("meta", attrs=attr)
            if tag and tag.get("content"):
                desc = tag["content"].strip()
                if len(desc) > 30:
                    return desc
        return None

    # ──────────────────────────────────────────────────────────────────
    # Card-level helpers (used during Phase 1 discovery)
    # ──────────────────────────────────────────────────────────────────
    def _extract_meta_from_card(self, card: Tag, field: str) -> Optional[str]:
        """Try to find author/date from a listing card element."""
        selectors = {
            "author": [".author", ".byline", "[rel='author']", ".writer"],
        }
        for sel in selectors.get(field, []):
            el = card.select_one(sel)
            if el:
                return el.get_text(strip=True)
        return None

    def _extract_date_from_card(self, card: Tag) -> Optional[datetime]:
        """Try <time> inside the listing card."""
        time_el = card.find("time", datetime=True)
        if time_el:
            return self._parse_date(time_el["datetime"])
        return None

    # ──────────────────────────────────────────────────────────────────
    # Utility
    # ──────────────────────────────────────────────────────────────────
    @staticmethod
    def _parse_date(date_str: str) -> Optional[datetime]:
        """Best-effort date parsing from various formats."""
        if not date_str:
            return None
        # Clean up
        date_str = date_str.strip()
        formats = [
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
            "%B %d, %Y",
            "%b %d, %Y",
            "%d %B %Y",
            "%d %b %Y",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(date_str, fmt)
            except ValueError:
                continue
        return None