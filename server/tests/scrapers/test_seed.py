"""Tests for the source seed-file parser (pure, no DB)."""

import functools

from tests.scrapers.conftest import FIXTURES_DIR
from tnl.scrapers import seed
from tnl.scrapers.seed import parse_seed_line

SEED_FILE = FIXTURES_DIR / "legacy_sources.txt"
load_seed_sources = functools.partial(seed.load_seed_sources, SEED_FILE)


class TestParseSeedLine:
    def test_valid_rss_line(self):
        row = parse_seed_line(
            "Simon Willison|https://simonwillison.net/|AI/ML|rss|"
            "https://simonwillison.net/atom/everything/||6"
        )
        assert row == {
            "name": "Simon Willison",
            "url": "https://simonwillison.net/",
            "category": "AI/ML",
            "scrape_method": "rss",
            "feed_url": "https://simonwillison.net/atom/everything/",
            "article_selector": None,
            "scrape_interval_hours": 6,
            "is_active": True,
        }

    def test_valid_playwright_line_with_selector(self):
        row = parse_seed_line(
            "Anthropic News|https://www.anthropic.com/news|AI/ML|playwright|"
            '|article a[href*="/news/"]|12'
        )
        assert row["scrape_method"] == "playwright"
        assert row["article_selector"] == 'article a[href*="/news/"]'
        assert row["feed_url"] is None
        assert row["scrape_interval_hours"] == 12

    def test_eight_field_layout_supported(self):
        # html/playwright rows carry an extra empty column before the selector
        row = parse_seed_line(
            "Anthropic News|https://www.anthropic.com/news|AI/ML|playwright|||"
            'article a[href*="/news/"]|12'
        )
        assert row is not None
        assert row["article_selector"] == 'article a[href*="/news/"]'
        assert row["feed_url"] is None
        assert row["scrape_interval_hours"] == 12

    def test_eight_field_layout_selector_in_either_slot(self):
        row = parse_seed_line("X|https://x.com|Cat|html||.cards a||24")
        assert row is not None
        assert row["article_selector"] == ".cards a"

    def test_comment_and_blank_lines_skipped(self):
        assert parse_seed_line("# a comment") is None
        assert parse_seed_line("") is None
        assert parse_seed_line("   ") is None

    def test_wrong_field_count_skipped(self):
        assert parse_seed_line("only|three|fields") is None

    def test_invalid_method_skipped(self):
        assert parse_seed_line("Name|https://x.com|Cat|ftp|||6") is None

    def test_bad_interval_falls_back_to_default(self):
        row = parse_seed_line("Name|https://x.com|Cat|rss|https://x.com/feed||soon")
        assert row["scrape_interval_hours"] == 6

    def test_empty_interval_defaults(self):
        row = parse_seed_line("Name|https://x.com|Cat|rss|https://x.com/feed||")
        assert row["scrape_interval_hours"] == 6


class TestSeedFile:
    """The real seed list must parse cleanly."""

    def test_seed_file_exists(self):
        assert SEED_FILE.exists(), f"seed file missing: {SEED_FILE}"

    def test_seed_file_parses_many_sources(self):
        rows = load_seed_sources()
        assert len(rows) >= 100, f"expected 100+ sources, got {len(rows)}"

    def test_all_rows_have_required_fields(self):
        for row in load_seed_sources():
            assert row["name"]
            assert row["url"].startswith("http")
            assert row["scrape_method"] in {"rss", "html", "playwright"}
            assert row["scrape_interval_hours"] > 0

    def test_rss_rows_have_feed_urls(self):
        rss_rows = [r for r in load_seed_sources() if r["scrape_method"] == "rss"]
        assert rss_rows, "no RSS sources in seed file"
        for row in rss_rows:
            assert row["feed_url"], f"RSS source without feed_url: {row['name']}"

    def test_no_duplicate_names(self):
        names = [r["name"] for r in load_seed_sources()]
        assert len(names) == len(set(names))
