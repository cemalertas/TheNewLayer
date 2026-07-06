"""Unit tests for the pure helpers in the Celery scraping tasks."""

import uuid
from datetime import datetime, timedelta, timezone

from app.agents.scraper_tasks import article_row, source_is_due
from app.scrapers.base import ScrapedArticle
from tests.conftest import MockSource


NOW = datetime(2026, 7, 4, 12, 0, 0, tzinfo=timezone.utc)


def make_source(**kw):
    defaults = dict(scrape_interval_hours=6, last_scraped_at=None)
    defaults.update(kw)
    src = MockSource()
    for key, value in defaults.items():
        setattr(src, key, value)
    return src


class TestSourceIsDue:
    def test_never_scraped_is_due(self):
        assert source_is_due(make_source(last_scraped_at=None), NOW)

    def test_recently_scraped_not_due(self):
        src = make_source(last_scraped_at=NOW - timedelta(hours=2))
        assert not source_is_due(src, NOW)

    def test_interval_elapsed_is_due(self):
        src = make_source(last_scraped_at=NOW - timedelta(hours=7))
        assert source_is_due(src, NOW)

    def test_exact_interval_boundary_is_due(self):
        src = make_source(last_scraped_at=NOW - timedelta(hours=6))
        assert source_is_due(src, NOW)

    def test_naive_last_scraped_treated_as_utc(self):
        src = make_source(
            last_scraped_at=(NOW - timedelta(hours=7)).replace(tzinfo=None)
        )
        assert source_is_due(src, NOW)

    def test_custom_interval_respected(self):
        src = make_source(
            scrape_interval_hours=24,
            last_scraped_at=NOW - timedelta(hours=12),
        )
        assert not source_is_due(src, NOW)


class TestArticleRow:
    def make_scraped(self, **kw):
        defaults = dict(
            url="https://example.com/a",
            title="Title",
            source_id="1",
            content="Body",
            summary="Sum",
            author="Jane",
            published_at=datetime(2026, 7, 1, 8, 0, 0, tzinfo=timezone.utc),
        )
        defaults.update(kw)
        return ScrapedArticle(**defaults)

    def test_maps_all_fields(self):
        source_id = uuid.uuid4()
        row = article_row(self.make_scraped(), source_id, NOW)

        assert row["url"] == "https://example.com/a"
        assert row["title"] == "Title"
        assert row["content"] == "Body"
        assert row["summary"] == "Sum"
        assert row["author"] == "Jane"
        assert row["published_at"].tzinfo is not None
        assert row["scraped_at"] == NOW
        assert row["source_id"] == source_id
        assert row["is_classified"] is False

    def test_long_title_and_author_truncated(self):
        row = article_row(
            self.make_scraped(title="t" * 5000, author="a" * 500),
            uuid.uuid4(),
            NOW,
        )
        assert len(row["title"]) == 1000
        assert len(row["author"]) == 255

    def test_missing_optionals_are_none(self):
        row = article_row(
            self.make_scraped(content=None, summary=None, author=None,
                              published_at=None),
            uuid.uuid4(),
            NOW,
        )
        assert row["content"] is None
        assert row["author"] is None
        assert row["published_at"] is None

    def test_naive_published_at_normalised_to_utc(self):
        row = article_row(
            self.make_scraped(published_at=datetime(2026, 7, 1, 8, 0, 0)),
            uuid.uuid4(),
            NOW,
        )
        assert row["published_at"].tzinfo == timezone.utc
