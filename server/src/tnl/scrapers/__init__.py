"""Scraper strategies — pick one via get_scraper(source)."""

from typing import Any

import httpx

from .base import BaseScraper, ScrapedArticle
from .html_scraper import HTMLScraper
from .rss_scraper import RSSscraper


def get_scraper(source: Any, *, client: httpx.AsyncClient | None = None) -> BaseScraper:
    """Return the right scraper instance for a source's scrape_method."""
    method = (getattr(source, "scrape_method", "") or "rss").lower()

    if method == "rss":
        return RSSscraper(source, client=client)
    if method == "html":
        return HTMLScraper(source, client=client)
    if method == "playwright":
        raise ValueError("playwright scraper is not part of this build")

    raise ValueError(f"Unknown scrape_method {method!r} for source {source}")


__all__ = ["BaseScraper", "ScrapedArticle", "get_scraper"]
