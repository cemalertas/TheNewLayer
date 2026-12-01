import logging
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


@dataclass
class ScrapedArticle:
    url: str
    title: str
    source_id: str
    content: str | None = None
    summary: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None
    video_url: str | None = None


DEFAULT_HEADERS = {"User-Agent": "tnl/0.1"}


class BaseScraper(ABC):
    def __init__(
        self,
        source: Any,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """
        Args:
            source:    Source row (or any object with the same attributes).
            transport: Optional httpx transport override. Tests pass an
                       httpx.MockTransport here so no real network is used.
            client:    Optional shared client. When given, the scraper uses it
                       and never closes it; otherwise it builds its own.
        """
        self.source = source
        self.transport = transport
        self.client = client

    @asynccontextmanager
    async def _open_client(self, **options: Any) -> AsyncIterator[httpx.AsyncClient]:
        """The shared client as it is, or a new one built from ``options`` and closed after."""
        if self.client is not None:
            yield self.client
            return
        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS, transport=self.transport, **options
        ) as client:
            yield client

    @abstractmethod
    async def scrape(self) -> list[ScrapedArticle]:
        pass

    async def run(self) -> list[ScrapedArticle]:
        start_time = time.time()
        try:
            articles = await self.scrape()
            duration = round(time.time() - start_time, 2)
            logger.info(f"[{self.source}] scraped {len(articles)} articles in {duration}s")
            return articles
        except Exception:
            duration = round(time.time() - start_time, 2)
            logger.exception(f"[{self.source}] scrape failed after {duration}s")
            raise
