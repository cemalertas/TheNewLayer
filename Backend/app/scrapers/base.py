from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
import time
from typing import Optional
from asyncio import AbstractEventLoop


@dataclass
class ScrapedArticle:
    url: str
    title: str
    source_id: str
    content: Optional[str] = None
    summary: Optional[str] = None
    author: Optional[str] = None
    published_at: Optional[datetime] = None


class BaseScraper(ABC):
    def __init__(self, source):
        self.source = source

    @abstractmethod
    async def scrape(self) -> list[ScrapedArticle]:
        pass


    async def run(self) -> list[ScrapedArticle]:
        start_time = time.time()
        try:
            articles = await self.scrape()
            duration = round(time.time() - start_time, 2)
            print(f"Done {self.source}Scraped {len(articles)} articles in {duration} seconds")
            return articles

        except Exception as e:
            duration = round(time.time() - start_time, 2)
            print(e)
            raise e



