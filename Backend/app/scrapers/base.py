import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import httpx

logger = logging.getLogger(__name__)


@dataclass
class ScrapedArticle:
    url: str
    title: str
    source_id: str
    content: Optional[str] = None
    summary: Optional[str] = None
    author: Optional[str] = None
    published_at: Optional[datetime] = None
    image_url: Optional[str] = None
    video_url: Optional[str] = None


class BaseScraper(ABC):
    def __init__(self, source, transport: Optional[httpx.AsyncBaseTransport] = None):
        """
        Args:
            source:    Source row (or any object with the same attributes).
            transport: Optional httpx transport override. Tests pass an
                       httpx.MockTransport here so no real network is used.
        """
        self.source = source
        self.transport = transport

    @abstractmethod
    async def scrape(self) -> list[ScrapedArticle]:
        pass

    async def run(self) -> list[ScrapedArticle]:
        start_time = time.time()
        try:
            articles = await self.scrape()
            duration = round(time.time() - start_time, 2)
            logger.info(
                f"[{self.source}] scraped {len(articles)} articles in {duration}s"
            )
            return articles
        except Exception:
            duration = round(time.time() - start_time, 2)
            logger.exception(f"[{self.source}] scrape failed after {duration}s")
            raise
