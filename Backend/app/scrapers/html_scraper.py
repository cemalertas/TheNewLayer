import httpx
from bs4 import BeautifulSoup
from typing import List
from urllib.parse import urljoin
from .base import BaseScraper, ScrapedArticle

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
        
        # Haberi saran ana kutuları seçiyoruz
        elements = soup.select(self.source.article_selector)
        
        for el in elements:
            link_tag = el.find("a", href=True)
            if not link_tag:
                continue
            
            # Başlığı linkin içindeki metinden veya elementin başından al
            title = link_tag.get_text(strip=True)
            if not title:
                title = el.get_text(strip=True)[:50] # Eğer başlık boşsa ilk 50 karakteri al
                
            url = urljoin(self.source.url, link_tag["href"])
            
            # Kartın içindeki tüm okunabilir metni boşluklarla birleştirerek al
            content = el.get_text(separator=" ", strip=True)
            
            articles.append(ScrapedArticle(
                url=url,
                title=title,
                source_id=str(self.source.id),
                content=content
            ))
            
        return articles