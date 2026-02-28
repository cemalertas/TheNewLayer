import feedparser
import httpx
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List

from .base import BaseScraper, ScrapedArticle


"""RSS is a service that shares news over time with a special channel ,the thing we do here is a rss already gives the news, but some websites
especially not gives the entire content we need, so we need to do scrape the link given by RSS """

def _parse_date(entry) -> datetime | None:
#Gets date with parsing rss content
    for field in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(field)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=timezone.utc)
            except Exception:
                pass

    # Fallback: raw string fields
    for field in ("published", "updated"):
        raw = entry.get(field)
        if raw:
            try:
                return parsedate_to_datetime(raw).astimezone(timezone.utc)
            except Exception:
                pass

    return None


def _best_content(entry) -> str:
    """Extract the richest available text from a feed entry."""
    # content[] is usually the full article body (Atom feeds)
    for content_block in entry.get("content", []):
        value = content_block.get("value", "").strip()
        if value:
            return value

    # summary is the next best (RSS 2.0 / most feeds)
    summary = entry.get("summary", "").strip()
    if summary:
        return summary

    return ""


class RSSscraper(BaseScraper):
    """
    Scrapes a source using its RSS/Atom feed URL.
    Expects self.source to have:
      - feed_url  : str   — the RSS/Atom endpoint
      - url       : str   — canonical site URL (used as fallback base)
      - id        : any   — stored on each ScrapedArticle as source_id
    """
    # Cap how many entries we process per run so we don't hammer the DB
    MAX_ENTRIES = 50

    async def scrape(self) -> List[ScrapedArticle]:
        feed_url: str = getattr(self.source, "feed_url", None) or self.source.url
        raw_xml = await self._fetch_feed(feed_url)
        feed = feedparser.parse(raw_xml)

        if feed.bozo and not feed.entries:
            # bozo=True means feedparser found a malformed feed.
            # If there are still entries we try anyway; if not, bail out.
            raise ValueError(
                f"Feed parse error for {feed_url}: {feed.get('bozo_exception')}"
            )

        articles: List[ScrapedArticle] = []

        for entry in feed.entries[: self.MAX_ENTRIES]:
            url = entry.get("link", "").strip()
            title = entry.get("title", "").strip()

            if not url or not title:
                continue

            content = _best_content(entry)
            author = entry.get("author", "").strip() or None
            published_at = _parse_date(entry)

            articles.append(
                ScrapedArticle(
                    url=url,
                    title=title,
                    source_id=str(self.source.id),
                    content=content,
                    summary=entry.get("summary", "").strip() or None,
                    author=author,
                    published_at=published_at,
                )
            )

        return articles

    async def _fetch_feed(self, url: str) -> bytes:
        headers = {
            "User-Agent": (
                "TheNewLayer/1.0 (feed aggregator; "
                "https://github.com/theNewLayer)"
            ),
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        }
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            return response.content

