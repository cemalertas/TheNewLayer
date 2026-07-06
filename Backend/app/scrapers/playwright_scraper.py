"""
Playwright Scraper — two-phase approach for JavaScript-heavy sites:
  Phase 1: Render the listing page with headless Chromium, discover article links
  Phase 2: Navigate to each article URL and extract the full rendered content

Uses Playwright because these sites require JS execution to display content
(Reddit, Substack, a16z, etc.)
"""

import asyncio
import logging
import re
from datetime import datetime
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from playwright.async_api import (
    async_playwright,
    Browser,
    BrowserContext,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from .base import BaseScraper, ScrapedArticle
from . import extraction

logger = logging.getLogger(__name__)

# ── Default selectors to try when extracting article body ──────────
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

# Tags / selectors to strip from extracted content
NOISE_SELECTORS = [
    "script", "style", "nav", "header", "footer", "aside",
    "form", "button", "iframe", "noscript", "svg",
    ".sidebar", ".widget", ".related", ".share", ".social",
    ".newsletter", ".subscribe", ".promo", ".advert",
    ".popup", ".modal", ".cookie", ".consent",
    ".comments", ".comment", ".breadcrumb", ".pagination",
    ".signup", ".login", ".menu", "[role='navigation']",
    "[role='banner']", "[role='contentinfo']",
]

# ── Rate limiting ──────────────────────────────────────────────────
REQUEST_DELAY_SECONDS = 2.0   # slightly higher than HTML scraper since these are heavier sites
MAX_ARTICLES_PER_RUN = 30     # lower cap — Playwright pages are expensive


class PlaywrightScraper(BaseScraper):
    """
    Two-phase Playwright scraper for JS-rendered sites.

    Source DB fields used:
        - source.url              : the listing/index page to discover articles
        - source.article_selector : CSS selector to find article cards on the listing page
        - source.content_selector : (optional) CSS selector for article body on detail pages
    """

    def __init__(self, source, transport=None):
        super().__init__(source, transport)
        # Instance attributes so tests (and per-source tuning) can override
        self.request_delay = REQUEST_DELAY_SECONDS
        self.max_articles = MAX_ARTICLES_PER_RUN

    async def scrape(self) -> List[ScrapedArticle]:
        articles: List[ScrapedArticle] = []

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                ],
            )

            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1920, "height": 1080},
                java_script_enabled=True,
            )

            try:
                # ── Phase 1: discover article links ────────────────────
                stubs = await self._discover_articles(context)
                logger.info(
                    f"[{self.source.name}] Discovered {len(stubs)} article links"
                )

                if not stubs:
                    return []

                stubs = stubs[: self.max_articles]

                # ── Phase 2: fetch full content for each article ───────
                base_domain = urlparse(self.source.url).netloc

                for stub in stubs:
                    try:
                        full_article = await self._fetch_full_content(context, stub)
                        articles.append(full_article)
                    except Exception as exc:
                        logger.warning(
                            f"[{self.source.name}] Failed to fetch {stub.url}: {exc}"
                        )
                        # Keep the stub with listing-page snippet
                        articles.append(stub)

                    # Rate-limit
                    if self.request_delay > 0:
                        target_domain = urlparse(stub.url).netloc
                        if target_domain == base_domain:
                            await asyncio.sleep(self.request_delay)
                        else:
                            await asyncio.sleep(self.request_delay * 0.5)

            finally:
                await context.close()
                await browser.close()

        return articles

    # ──────────────────────────────────────────────────────────────────
    # Phase 1: Discover article URLs from the JS-rendered listing page
    # ──────────────────────────────────────────────────────────────────
    async def _discover_articles(
        self, context: BrowserContext
    ) -> List[ScrapedArticle]:
        """Render the listing page and extract article stubs."""
        page = await context.new_page()
        stubs: List[ScrapedArticle] = []

        try:
            await page.goto(
                self.source.url,
                wait_until="domcontentloaded",
                timeout=60000,
            )

            # Wait for the article cards to appear
            try:
                await page.wait_for_selector(
                    self.source.article_selector, timeout=15000
                )
            except PlaywrightTimeoutError:
                logger.warning(
                    f"[{self.source.name}] Timeout waiting for "
                    f"'{self.source.article_selector}' on listing page"
                )
                return []

            # Optional: scroll down to trigger lazy-loaded content
            await self._scroll_to_load(page)

            elements = await page.query_selector_all(self.source.article_selector)
            seen_urls: set[str] = set()

            for el in elements:
                try:
                    stub = await self._parse_listing_card(el)
                    if stub and stub.url not in seen_urls:
                        seen_urls.add(stub.url)
                        stubs.append(stub)
                except Exception as item_err:
                    logger.debug(
                        f"[{self.source.name}] Skipped a listing item: {item_err}"
                    )
                    continue

        except PlaywrightTimeoutError:
            logger.error(
                f"[{self.source.name}] Timeout loading listing page {self.source.url}"
            )
        except Exception as exc:
            logger.error(f"[{self.source.name}] Listing page error: {exc}")
        finally:
            await page.close()

        return stubs

    async def _parse_listing_card(self, el) -> Optional[ScrapedArticle]:
        """Extract URL, title, and snippet from a single listing card element."""
        # ── Find the link ──────────────────────────────────────────
        tag_name = await el.evaluate("node => node.tagName.toLowerCase()")

        if tag_name == "a":
            href = await el.get_attribute("href")
            link_element = el
        else:
            link_element = await el.query_selector("a")
            href = await link_element.get_attribute("href") if link_element else None

        if not href:
            return None

        url = urljoin(self.source.url, href)

        # Skip non-http links
        if not url.startswith(("http://", "https://")):
            return None

        # ── Find the title ─────────────────────────────────────────
        title = ""

        # 1) Try heading tags inside the card
        heading = await el.query_selector("h1, h2, h3, h4, h5, h6")
        if heading:
            title = (await heading.inner_text()).strip()

        # 2) Fall back to link text
        if not title and link_element:
            title = (await link_element.inner_text()).strip()

        # ── Snippet from the card ──────────────────────────────────
        content = (await el.inner_text()).strip()

        # 3) Last resort: first line of card text
        if not title and content:
            title = content.split("\n")[0].strip()

        if not title or not url:
            return None

        # ── Try to find date in the card ───────────────────────────
        published_at = await self._extract_date_from_card(el)

        # ── Try to find author in the card ─────────────────────────
        author = await self._extract_author_from_card(el)

        return ScrapedArticle(
            url=url,
            title=title[:300],  # safety cap on title length
            source_id=str(self.source.id),
            content=content,    # will be replaced in Phase 2
            author=author,
            published_at=published_at,
        )

    # ──────────────────────────────────────────────────────────────────
    # Phase 2: Navigate to each article and extract full content
    # ──────────────────────────────────────────────────────────────────
    async def _fetch_full_content(
        self, context: BrowserContext, stub: ScrapedArticle
    ) -> ScrapedArticle:
        """Open the article page in a new tab and extract the full body."""
        page = await context.new_page()

        try:
            await page.goto(stub.url, wait_until="domcontentloaded", timeout=45000)

            # Give dynamic content a moment to render
            await page.wait_for_timeout(2000)

            # ── Extract title ──────────────────────────────────────
            page_title = await self._extract_title(page)
            if page_title and len(page_title) > len(stub.title):
                stub.title = page_title

            # ── Extract author ─────────────────────────────────────
            if not stub.author:
                stub.author = await self._extract_author(page)

            # ── Extract published date ─────────────────────────────
            if not stub.published_at:
                stub.published_at = await self._extract_published_date(page)

            # ── Extract summary from meta tags ─────────────────────
            summary = await self._extract_meta_description(page)
            if summary:
                stub.summary = summary

            # ── Extract full article body ──────────────────────────
            content_selector = getattr(self.source, "content_selector", None)
            body_text = await self._extract_body(page, content_selector)

            if body_text and len(body_text) > 100:
                stub.content = body_text
            # else: keep the listing snippet as fallback

        except PlaywrightTimeoutError:
            logger.warning(f"[{self.source.name}] Timeout loading {stub.url}")
        except Exception as exc:
            logger.warning(f"[{self.source.name}] Error extracting {stub.url}: {exc}")
        finally:
            await page.close()

        return stub

    # ──────────────────────────────────────────────────────────────────
    # Content extraction helpers (Playwright-based)
    # ──────────────────────────────────────────────────────────────────
    async def _extract_body(
        self, page: Page, content_selector: Optional[str] = None
    ) -> str:
        """
        Find the main article container and extract clean text.
        Strips noise elements (nav, ads, comments, etc.) before extraction.
        """
        # 1) Remove noise elements from the page DOM first
        await self._strip_noise(page)

        # 2) Find the best container
        container = None

        if content_selector:
            container = await page.query_selector(content_selector)

        if not container:
            for selector in ARTICLE_BODY_SELECTORS:
                candidate = await page.query_selector(selector)
                if candidate:
                    text_len = await candidate.evaluate(
                        "el => el.innerText ? el.innerText.length : 0"
                    )
                    if text_len > 200:
                        container = candidate
                        break

        if not container:
            container = await page.query_selector("body")

        if not container:
            return ""

        # 3) Extract text from paragraphs and headings for cleaner output
        body_text = await container.evaluate("""
            (el) => {
                const tags = el.querySelectorAll('p, h1, h2, h3, h4, h5, h6, li, blockquote, pre');
                const parts = [];
                for (const tag of tags) {
                    const text = tag.innerText?.trim();
                    if (text && text.length > 20) {
                        parts.push(text);
                    }
                }
                // If structured extraction is too short, fall back to full text
                const structured = parts.join('\\n\\n');
                if (structured.length > 200) {
                    return structured;
                }
                return el.innerText || '';
            }
        """)

        # Clean up whitespace
        body_text = re.sub(r"\n{3,}", "\n\n", body_text)
        body_text = re.sub(r"[ \t]{2,}", " ", body_text)

        return body_text.strip()

    async def _strip_noise(self, page: Page) -> None:
        """Remove non-content elements from the live DOM."""
        combined_selector = ", ".join(NOISE_SELECTORS)
        await page.evaluate(
            """(selector) => {
                document.querySelectorAll(selector).forEach(el => el.remove());
            }""",
            combined_selector,
        )

    async def _extract_title(self, page: Page) -> Optional[str]:
        """Try og:title → <h1> → <title>."""
        title = await page.evaluate("""
            () => {
                const og = document.querySelector('meta[property="og:title"]');
                if (og && og.content) return og.content.trim();

                const h1 = document.querySelector('h1');
                if (h1 && h1.innerText) return h1.innerText.trim();

                if (document.title) {
                    // Split only on space-surrounded separators so hyphenated
                    // titles like "Sci-Fi Rundown" survive intact
                    return document.title.split(/\\s+[|\\-–—]\\s+/)[0].trim();
                }
                return null;
            }
        """)
        return title

    async def _extract_author(self, page: Page) -> Optional[str]:
        """Try meta tags → schema.org → common class patterns."""
        author = await page.evaluate("""
            () => {
                // Meta tags
                const metaSelectors = [
                    'meta[name="author"]',
                    'meta[property="article:author"]',
                    'meta[name="dc.creator"]',
                ];
                for (const sel of metaSelectors) {
                    const el = document.querySelector(sel);
                    if (el && el.content) return el.content.trim();
                }

                // Common class patterns
                const classSelectors = [
                    '[rel="author"]',
                    '.author-name',
                    '.byline',
                    '.post-author',
                    '[itemprop="author"]',
                ];
                for (const sel of classSelectors) {
                    const el = document.querySelector(sel);
                    if (el && el.innerText) {
                        const text = el.innerText.trim();
                        if (text.length < 100) return text;
                    }
                }

                return null;
            }
        """)
        return author

    async def _extract_published_date(self, page: Page) -> Optional[datetime]:
        """Try meta tags → <time datetime>."""
        date_str = await page.evaluate("""
            () => {
                const metaSelectors = [
                    'meta[property="article:published_time"]',
                    'meta[name="date"]',
                    'meta[name="dc.date"]',
                    'meta[property="og:article:published_time"]',
                ];
                for (const sel of metaSelectors) {
                    const el = document.querySelector(sel);
                    if (el && el.content) return el.content.trim();
                }

                const timeEl = document.querySelector('time[datetime]');
                if (timeEl) return timeEl.getAttribute('datetime');

                return null;
            }
        """)
        return self._parse_date(date_str) if date_str else None

    async def _extract_meta_description(self, page: Page) -> Optional[str]:
        """Extract summary from og:description or meta description."""
        desc = await page.evaluate("""
            () => {
                const selectors = [
                    'meta[property="og:description"]',
                    'meta[name="description"]',
                    'meta[name="twitter:description"]',
                ];
                for (const sel of selectors) {
                    const el = document.querySelector(sel);
                    if (el && el.content && el.content.trim().length > 30) {
                        return el.content.trim();
                    }
                }
                return null;
            }
        """)
        return desc

    # ──────────────────────────────────────────────────────────────────
    # Card-level helpers (Phase 1)
    # ──────────────────────────────────────────────────────────────────
    async def _extract_date_from_card(self, el) -> Optional[datetime]:
        """Try to find a <time datetime> inside the listing card."""
        date_str = await el.evaluate("""
            (node) => {
                const t = node.querySelector('time[datetime]');
                return t ? t.getAttribute('datetime') : null;
            }
        """)
        return self._parse_date(date_str) if date_str else None

    async def _extract_author_from_card(self, el) -> Optional[str]:
        """Try common author selectors inside the listing card."""
        author = await el.evaluate("""
            (node) => {
                const selectors = ['.author', '.byline', '[rel="author"]', '.writer'];
                for (const sel of selectors) {
                    const el = node.querySelector(sel);
                    if (el && el.innerText) {
                        const text = el.innerText.trim();
                        if (text.length < 100) return text;
                    }
                }
                return null;
            }
        """)
        return author

    # ──────────────────────────────────────────────────────────────────
    # Scroll helper — trigger lazy-loaded content
    # ──────────────────────────────────────────────────────────────────
    async def _scroll_to_load(self, page: Page, max_scrolls: int = 3) -> None:
        """Scroll down gradually to trigger lazy-loaded article cards."""
        for _ in range(max_scrolls):
            await page.evaluate("window.scrollBy(0, window.innerHeight)")
            await page.wait_for_timeout(800)

    # ──────────────────────────────────────────────────────────────────
    # Utility
    # ──────────────────────────────────────────────────────────────────
    @staticmethod
    def _parse_date(date_str: Optional[str]) -> Optional[datetime]:
        """Best-effort date parsing (shared with the other scrapers)."""
        return extraction.parse_date(date_str)