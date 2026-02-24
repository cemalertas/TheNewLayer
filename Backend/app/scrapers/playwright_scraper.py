from playwright.async_api import async_playwright
from typing import List
from .base import BaseScraper, ScrapedArticle
from urllib.parse import urljoin

class PlaywrightScraper(BaseScraper):
    async def scrape(self) -> List[ScrapedArticle]:
        articles = []
        async with async_playwright() as p:
            # Docker uyumluluğu için args eklendi
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-setuid-sandbox"]
            )
            page = await browser.new_page()
            
            try:
                await page.goto(self.source.url, wait_until="networkidle", timeout=60000)
                
                # Elementlerin yüklenmesi için kısa bir bekleme
                await page.wait_for_selector(self.source.article_selector, timeout=15000)
                
                elements = await page.query_selector_all(self.source.article_selector)
                
                for el in elements:
                    title = await el.inner_text()
                    link_handle = await el.query_selector("a")
                    href = await link_handle.get_attribute("href") if link_handle else None
                    
                    if title and href:
                        url = urljoin(self.source.url, href)
                        articles.append(ScrapedArticle(
                            url=url,
                            title=title.strip(),
                            source_id=self.source.id
                        ))
            except Exception as e:
                print(f"Scraping error for {self.source.name}: {e}")
            finally:
                await browser.close()
                
        return articles