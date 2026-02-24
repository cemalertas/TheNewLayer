from playwright.async_api import async_playwright
from typing import List
from urllib.parse import urljoin
from .base import BaseScraper, ScrapedArticle

class PlaywrightScraper(BaseScraper):
    async def scrape(self) -> List[ScrapedArticle]:
        articles = []
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-setuid-sandbox"]
            )
            page = await browser.new_page()
            
            try:
                await page.goto(self.source.url, wait_until="networkidle", timeout=60000)
                await page.wait_for_selector(self.source.article_selector, timeout=15000)
                
                elements = await page.query_selector_all(self.source.article_selector)
                
                for el in elements:
                    # Linki bul
                    link_handle = await el.query_selector("a")
                    href = await link_handle.get_attribute("href") if link_handle else None
                    
                    if not href:
                        continue
                        
                    # Başlık için önce linkin içine bak
                    title = await link_handle.inner_text()
                    
                    # Kartın içindeki TÜM metni content olarak çek
                    content = await el.inner_text()
                    
                    if not title.strip():
                        # Linkin içinde düzgün metin yoksa, content'in ilk satırını başlık kabul et
                        title = content.split('\n')[0]
                        
                    if title and href:
                        url = urljoin(self.source.url, href)
                        articles.append(ScrapedArticle(
                            url=url,
                            title=title.strip(),
                            source_id=str(self.source.id),
                            content=content.strip()
                        ))
            except Exception as e:
                # self.source.name yerine ID'yi yazdırıyoruz (name alanı henüz belli değilse diye)
                print(f"Scraping error for source_id {self.source.id}: {e}")
            finally:
                await browser.close()
                
        return articles