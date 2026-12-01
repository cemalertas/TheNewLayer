"""The ``scraper`` connector: an outlet's feed (or listing page) read by a ported legacy scraper.

The row's config says how: ``scrape_method`` (``rss`` or ``html``), ``url``, ``feed_url`` for a
feed, ``article_selector`` and ``content_selector`` for a listing, and ``fetch_full_content``
(false for every outlet of the attention panel). The scraper gets the fetcher's strict client,
so each request is throttled and capped by the fetcher and refused unless it answers HTTP 200.

A snapshot source: no cursor, and a poll that was missed cannot be made up. Every run stores
what the feed lists now; storing is idempotent. The record is one article: ``external_id`` is
its canonical URL, which is also its only id (scheme ``url``).

Errors: a scraper's ``ValueError`` (an unreadable feed, an unknown method), any ``httpx.HTTPError``
and any ``FetchError`` become ``SourceError``; ``BudgetExhaustedError`` passes through unchanged
(P8). A feed that yields no article at all is a ``SourceError`` too: an outlet's feed is never
honestly empty, and a bot wall can answer with an empty one.

Known limit: these requests are capped by raw size and do not get the fetcher's retries (the
strict client is plain httpx under the polite transport).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx

from tnl.config import Settings
from tnl.connectors.base import SourceError, convert_rows, register
from tnl.fetch.client import BudgetExhaustedError, Fetcher, FetchError
from tnl.ids import canonical_url, ids_from_text
from tnl.ingest import Page, RawRecord
from tnl.scrapers import ScrapedArticle, get_scraper

MAX_REASON_CHARS = 300


def _source(config: Mapping[str, Any]) -> SimpleNamespace:
    """The object the scrapers read, built from the row's config."""
    url = config.get("url")
    if not isinstance(url, str) or not url.strip():
        raise SourceError("config error: url is missing")
    method = config.get("scrape_method", "rss")
    if not isinstance(method, str):
        raise SourceError(f"config error: scrape_method must be a string, not {method!r}")
    return SimpleNamespace(
        id=url,
        name=url,
        url=url,
        scrape_method=method,
        feed_url=config.get("feed_url"),
        article_selector=config.get("article_selector"),
        content_selector=config.get("content_selector"),
        fetch_full_content=bool(config.get("fetch_full_content", False)),
    )


def article_row(article: ScrapedArticle) -> dict[str, Any]:
    """The scraped article as plain JSON (the record's ``raw``)."""
    moment = article.published_at
    return {
        "url": article.url,
        "title": article.title,
        "content": article.content,
        "summary": article.summary,
        "author": article.author,
        "published_at": None if moment is None else moment.isoformat(),
        "image_url": article.image_url,
        "video_url": article.video_url,
    }


def to_record(raw: Mapping[str, Any]) -> RawRecord:
    url = canonical_url(str(raw["url"]))
    if url is None:
        raise ValueError(f"not an http(s) address: {raw['url']!r}")
    title = str(raw["title"])
    body = str(raw.get("content") or "")
    stamp = raw.get("published_at")
    published = None if stamp is None else datetime.fromisoformat(str(stamp))
    if published is not None and published.tzinfo is not None:
        published = published.astimezone(UTC)
    author = str(raw["author"]).strip() if raw.get("author") else ""
    return RawRecord(
        external_id=url,
        kind="article",
        url=url,
        title=title,
        body=body,
        authors=(author,) if author else (),
        published_at=published,
        ids=(("url", url),),
        links=tuple(
            ("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}")
        ),
        raw=raw,
    )


class ScraperConnector:
    name = "scraper"
    snapshot = True

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        return to_record(raw)

    async def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: datetime,
        settings: Settings,
    ) -> AsyncIterator[Page]:
        source = _source(config)
        try:
            scraper = get_scraper(source, client=fetcher.strict_client)
            articles = await scraper.scrape()
        except BudgetExhaustedError:
            raise  # P8: never an error of the source; the run closes as partial and is deferred
        except (FetchError, ValueError, httpx.HTTPError) as exc:
            reason = f"{type(exc).__name__}: {exc}"[:MAX_REASON_CHARS]
            raise SourceError(f"the scraper failed: {reason}") from exc
        if not articles:
            raise SourceError("the feed lists no article")
        records, rejected = convert_rows([article_row(a) for a in articles], to_record)
        yield Page(records=records, rejected=rejected, available=len(articles))


register(ScraperConnector())
