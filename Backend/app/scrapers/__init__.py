"""Scraper strategies — pick one via get_scraper(source)."""

from .base import BaseScraper, ScrapedArticle
from .rss_scraper import RSSscraper
from .html_scraper import HTMLScraper


def get_scraper(source) -> BaseScraper:
    """Return the right scraper instance for a source's scrape_method."""
    method = (getattr(source, "scrape_method", "") or "rss").lower()

    if method == "rss":
        return RSSscraper(source)
    if method == "html":
        return HTMLScraper(source)
    if method == "playwright":
        # Imported lazily: the playwright package is heavy and only
        # needed by workers that actually scrape JS-rendered sources.
        from .playwright_scraper import PlaywrightScraper
        return PlaywrightScraper(source)

    raise ValueError(f"Unknown scrape_method {method!r} for source {source}")


__all__ = ["BaseScraper", "ScrapedArticle", "get_scraper"]
