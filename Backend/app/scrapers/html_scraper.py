import httpx
from bs4 import BeautifulSoup
from typing import List
from .base import BaseScraper, ScrapedArticle
from urllib.parse import urljoin

class HTMLScraper(BaseScraper):
    async def scrape(self) -> List[ScrapedArticle]:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        
        async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
            response = await client.get(self.source.url, follow_redirects=True)
            response.raise_for_status()
            
        soup = BeautifulSoup(response.text, "html.parser")
        articles = []
        
        # self.source.article_selector DB'den gelen CSS selector olmalı
        elements = soup.select(self.source.article_selector)
        
        for el in elements:
            link_tag = el.find("a", href=True)
            if not link_tag:
                continue
            
            title = el.get_text(strip=True)
            url = urljoin(self.source.url, link_tag["href"])
            
            articles.append(ScrapedArticle(
                url=url,
                title=title,
                source_id=self.source.id,
                content=None  # Gerekirse detay sayfasına gidip çekilebilir
            ))
            
        return articles