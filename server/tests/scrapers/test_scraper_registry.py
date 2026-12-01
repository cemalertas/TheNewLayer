"""Tests for the scrape_method → scraper class registry."""

import pytest

from tests.scrapers.conftest import MockSource
from tnl.scrapers import get_scraper
from tnl.scrapers.html_scraper import HTMLScraper
from tnl.scrapers.rss_scraper import RSSscraper


def test_rss_method(rss=None):
    scraper = get_scraper(MockSource(scrape_method="rss"))
    assert isinstance(scraper, RSSscraper)


def test_html_method():
    scraper = get_scraper(MockSource(scrape_method="html"))
    assert isinstance(scraper, HTMLScraper)


def test_method_is_case_insensitive():
    assert isinstance(get_scraper(MockSource(scrape_method="RSS")), RSSscraper)


def test_missing_method_defaults_to_rss():
    assert isinstance(get_scraper(MockSource(scrape_method="")), RSSscraper)


def test_playwright_method():
    playwright = pytest.importorskip("playwright")  # noqa: F841
    from tnl.scrapers.playwright_scraper import PlaywrightScraper

    scraper = get_scraper(MockSource(scrape_method="playwright"))
    assert isinstance(scraper, PlaywrightScraper)


def test_unknown_method_raises():
    with pytest.raises(ValueError, match="Unknown scrape_method"):
        get_scraper(MockSource(scrape_method="carrier-pigeon"))
