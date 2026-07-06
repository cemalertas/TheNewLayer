"""
RSS/Atom scraper.

RSS feeds announce new articles, but many feeds only carry a short summary
instead of the full body. So this scraper works in two phases:

  Phase 1: parse the feed and build one ScrapedArticle per entry
  Phase 2: for entries whose feed content is too short, follow the entry
           link and extract the full article body from the page itself
           (disable per-source with source.fetch_full_content = False)
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urljoin

import feedparser
import httpx
from bs4 import BeautifulSoup

from .base import BaseScraper, ScrapedArticle
from . import extraction

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "TheNewLayer/1.0 (feed aggregator; https://github.com/theNewLayer)"
    ),
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
}


def _parse_entry_date(entry) -> Optional[datetime]:
    """Get a UTC datetime from a feed entry, trying parsed then raw fields."""
    for field in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(field)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                pass

    # Fallback: raw string fields
    for field in ("published", "updated", "created"):
        raw = entry.get(field)
        if raw:
            parsed = extraction.parse_date(raw)
            if parsed:
                return extraction.to_utc(parsed)

    return None


def _entry_author(entry) -> Optional[str]:
    """Extract author(s) from the various shapes feeds use."""
    author = (entry.get("author") or "").strip()
    if author:
        return author

    # Atom feeds / arXiv: list of {"name": ...} dicts
    authors = entry.get("authors") or []
    names = [a.get("name", "").strip() for a in authors if isinstance(a, dict)]
    names = [n for n in names if n]
    if names:
        return ", ".join(names)

    # Dublin Core
    creator = (entry.get("dc_creator") or "").strip()
    return creator or None


def _entry_media(entry) -> tuple[Optional[str], Optional[str]]:
    """(image_url, video_url) from Media-RSS tags and enclosures."""
    image = video = None

    def classify(url: str, mime: str, medium: str) -> None:
        nonlocal image, video
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")):
            return
        mime, medium = (mime or "").lower(), (medium or "").lower()
        if not video and (mime.startswith("video") or medium == "video"):
            video = url
        elif not image and (
            mime.startswith("image")
            or medium == "image"
            or (not mime and not medium)
        ):
            image = url

    for m in entry.get("media_content", []) or []:
        classify(m.get("url"), m.get("type"), m.get("medium"))
    for m in entry.get("media_thumbnail", []) or []:
        if not image:
            classify(m.get("url"), "image", "image")
    for link in entry.get("links", []) or []:
        if link.get("rel") == "enclosure":
            classify(link.get("href"), link.get("type"), "")

    return image, video


def _best_content(entry) -> str:
    """Extract the richest available text from a feed entry (as plain text)."""
    # content[] is usually the full article body (Atom feeds)
    for content_block in entry.get("content", []):
        value = extraction.html_to_text(content_block.get("value", ""))
        if value:
            return value

    # summary is the next best (RSS 2.0 / most feeds)
    return extraction.html_to_text(entry.get("summary", ""))


class RSSscraper(BaseScraper):
    """
    Scrapes a source using its RSS/Atom feed URL.

    Expects self.source to have:
      - feed_url : str  — the RSS/Atom endpoint
      - url      : str  — canonical site URL (used as fallback base)
      - id       : any  — stored on each ScrapedArticle as source_id

    Optional source attributes:
      - fetch_full_content : bool — follow entry links to get full bodies
                                    when the feed content is short (default True)
      - content_selector   : str  — CSS selector for the article body on
                                    the destination pages
    """

    # Cap how many entries we process per run so we don't hammer the DB
    MAX_ENTRIES = 50
    # Feed content shorter than this is considered a stub worth enriching
    FULL_CONTENT_MIN_CHARS = 500
    # Some feeds (Slashdot…) put the ENTIRE post in <description>; a
    # "summary" longer than this is really content, not a summary — store
    # None and let the classifier / page meta description provide a real one
    MAX_SUMMARY_CHARS = 600
    # Cap how many article pages we fetch per run in Phase 2
    MAX_FULL_FETCHES = 25
    # Parallel page fetches in Phase 2
    FETCH_CONCURRENCY = 5

    async def scrape(self) -> List[ScrapedArticle]:
        feed_url: str = getattr(self.source, "feed_url", None) or self.source.url

        async with httpx.AsyncClient(
            timeout=20.0,
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            transport=self.transport,
        ) as client:
            raw_xml = await self._fetch_feed(client, feed_url)
            feed = feedparser.parse(raw_xml)

            if feed.bozo and not feed.entries:
                # bozo=True means feedparser found a malformed feed.
                # If there are still entries we try anyway; if not, bail out.
                raise ValueError(
                    f"Feed parse error for {feed_url}: {feed.get('bozo_exception')}"
                )

            base_url = feed.feed.get("link") or self.source.url
            articles: List[ScrapedArticle] = []
            seen_urls: set[str] = set()

            for entry in feed.entries[: self.MAX_ENTRIES]:
                raw_link = (entry.get("link") or "").strip()
                title = extraction.html_to_text(entry.get("title", ""))

                if not raw_link or not title:
                    continue

                # Resolve relative links and deduplicate within this run
                url = urljoin(base_url, raw_link)
                if not url.startswith(("http://", "https://")) or url in seen_urls:
                    continue
                seen_urls.add(url)

                summary = extraction.html_to_text(entry.get("summary", ""))
                if len(summary) > self.MAX_SUMMARY_CHARS:
                    summary = ""
                image_url, video_url = _entry_media(entry)

                articles.append(
                    ScrapedArticle(
                        url=url,
                        title=title,
                        source_id=str(self.source.id),
                        content=_best_content(entry),
                        summary=summary or None,
                        author=_entry_author(entry),
                        published_at=_parse_entry_date(entry),
                        image_url=image_url,
                        video_url=video_url,
                    )
                )

            # ── Phase 2: enrich entries whose feed content is just a stub ──
            if getattr(self.source, "fetch_full_content", True):
                await self._enrich_short_articles(client, articles)

            return articles

    async def _fetch_feed(self, client: httpx.AsyncClient, url: str) -> bytes:
        response = await client.get(url)
        response.raise_for_status()
        return response.content

    # ──────────────────────────────────────────────────────────────────
    # Phase 2: fetch full bodies for stub entries
    # ──────────────────────────────────────────────────────────────────
    async def _enrich_short_articles(
        self, client: httpx.AsyncClient, articles: List[ScrapedArticle]
    ) -> None:
        """Follow entry links for articles whose feed content is short."""
        stubs = [
            a for a in articles
            if len(a.content or "") < self.FULL_CONTENT_MIN_CHARS
        ][: self.MAX_FULL_FETCHES]

        if not stubs:
            return

        semaphore = asyncio.Semaphore(self.FETCH_CONCURRENCY)

        async def enrich(article: ScrapedArticle) -> None:
            async with semaphore:
                try:
                    await self._fetch_full_content(client, article)
                except Exception as exc:
                    # Keep the feed-provided stub content on any failure
                    logger.debug(
                        f"[{self.source}] full-content fetch failed "
                        f"for {article.url}: {exc}"
                    )

        await asyncio.gather(*(enrich(a) for a in stubs))

    async def _fetch_full_content(
        self, client: httpx.AsyncClient, article: ScrapedArticle
    ) -> None:
        response = await client.get(article.url)
        response.raise_for_status()

        content_type = response.headers.get("content-type", "")
        if content_type and "html" not in content_type:
            return  # PDFs, images, etc. — nothing to extract

        soup = BeautifulSoup(response.text, "html.parser")

        # Media first — extract_body() strips <figure>/<iframe> while cleaning
        if not article.image_url:
            article.image_url = extraction.extract_image(soup, article.url)
        if not article.video_url:
            article.video_url = extraction.extract_video(soup, article.url)

        content_selector = getattr(self.source, "content_selector", None)
        body = extraction.extract_body(soup, content_selector)
        if len(body) > len(article.content or ""):
            article.content = body

        if not article.summary:
            article.summary = extraction.extract_meta_description(soup)
        if not article.author:
            article.author = extraction.extract_author(soup)
        if not article.published_at:
            article.published_at = extraction.to_utc(
                extraction.extract_published_date(soup)
            )
