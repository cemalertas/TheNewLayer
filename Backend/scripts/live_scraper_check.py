"""
live_scraper_check.py — MANUAL live-network scraping check (not a unit test).

Hits real websites and writes a results report. For the automated offline
test suite, run `pytest` from Backend/ instead.

Location: Backend/scripts/live_scraper_check.py

Usage:
    cd Backend
    python scripts/live_scraper_check.py               # run all
    python scripts/live_scraper_check.py rss           # RSS only
    python scripts/live_scraper_check.py html          # HTML only
    python scripts/live_scraper_check.py playwright    # Playwright only
    python scripts/live_scraper_check.py html pw       # multiple
"""

import asyncio
import sys
import os
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

# ── Path: Backend/tests/ → add Backend/ to sys.path ───────────────
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.scrapers.html_scraper import HTMLScraper
from app.scrapers.playwright_scraper import PlaywrightScraper
from app.scrapers.rss_scraper import RSSscraper


@dataclass
class MockSource:
    id: int
    name: str
    url: str
    article_selector: str = ""
    feed_url: str = ""
    content_selector: Optional[str] = None
    scrape_method: str = "rss"
    category: str = "General Tech"
    is_active: bool = True

    def __str__(self) -> str:
        return f"[{self.scrape_method.upper()}] {self.name}"


# ══════════════════════════════════════════════════════════════════
# TEST SOURCES
# ══════════════════════════════════════════════════════════════════

RSS_SOURCES = [
    MockSource(
        id=100, name="TechCrunch",
        url="https://techcrunch.com",
        feed_url="https://techcrunch.com/feed/",
        scrape_method="rss",
    ),
    MockSource(
        id=101, name="Ars Technica",
        url="https://arstechnica.com",
        feed_url="https://feeds.arstechnica.com/arstechnica/index",
        scrape_method="rss",
    ),
    MockSource(
        id=102, name="Hacker News",
        url="https://news.ycombinator.com",
        feed_url="https://news.ycombinator.com/rss",
        scrape_method="rss",
    ),
]

HTML_SOURCES = [
    MockSource(
        id=200, name="DEV Community",
        url="https://dev.to",
        article_selector=".crayons-story",
        content_selector=".crayons-article__main",
        scrape_method="html",
    ),
    MockSource(
        id=201, name="GitHub Trending",
        url="https://github.com/trending",
        article_selector="article.Box-row",
        content_selector=".markdown-body",
        scrape_method="html",
    ),
    MockSource(
        id=202, name="Stack Overflow Blog",
        url="https://stackoverflow.blog",
        article_selector="article",
        content_selector=".post-content, .entry-content, article",
        scrape_method="html",
    ),
]

PLAYWRIGHT_SOURCES = [
    MockSource(
        id=300, name="Reddit r/programming",
        url="https://www.reddit.com/r/programming/",
        article_selector="article, shreddit-post",
        scrape_method="playwright",
    ),
    MockSource(
        id=301, name="a16z Blog",
        url="https://a16z.com/news-content",
        article_selector=".article-card, article",
        scrape_method="playwright",
    ),
    MockSource(
        id=302, name="Substack Explore (Tech)",
        url="https://substack.com/explore/technology",
        article_selector="article, .post-preview",
        scrape_method="playwright",
    ),
]


# ══════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════

def content_status(content: Optional[str]) -> str:
    length = len(content or "")
    if length > 500:  return "✅ FULL"
    if length > 0:    return "⚠️  SHORT"
    return "❌ EMPTY"


def write_article(f, index: int, article, full_content: bool = False):
    f.write(f"\n{'─' * 60}\n")
    f.write(f"  #{index}\n")
    f.write(f"  Title:     {article.title}\n")
    f.write(f"  URL:       {article.url}\n")
    f.write(f"  Author:    {article.author or '—'}\n")
    f.write(f"  Published: {article.published_at or '—'}\n")
    f.write(f"  Summary:   {(article.summary or '—')[:200]}\n")
    f.write(f"  Content:   {len(article.content or '')} chars\n")

    if full_content and article.content:
        f.write(f"\n  ── Full Content ──\n{article.content}\n")
    elif article.content:
        preview = article.content[:500].replace("\n", " ↵ ")
        f.write(f"\n  ── Preview ──\n  {preview}...\n")


# ══════════════════════════════════════════════════════════════════
# TEST RUNNERS
# ══════════════════════════════════════════════════════════════════

async def test_rss(f, max_per_source: int = 3):
    f.write(f"\n\n{'█' * 70}\n  RSS SCRAPER TESTS\n{'█' * 70}\n")

    for source in RSS_SOURCES:
        print(f"\n🔶 RSS: {source.name} → {source.feed_url}")
        start = time.time()

        try:
            articles = await RSSscraper(source).run()
            dur = round(time.time() - start, 2)
            print(f"   ✅ {len(articles)} articles in {dur}s")

            f.write(f"\n\n{'=' * 70}\n")
            f.write(f"  {source.name} | {len(articles)} articles | {dur}s\n")

            for i, a in enumerate(articles[:max_per_source], 1):
                print(f"   {i}. {a.title[:75]}")
                write_article(f, i, a)

        except Exception as e:
            print(f"   ❌ FAILED: {e}")
            f.write(f"\n  {source.name} — ❌ ERROR: {e}\n")


async def test_html(f, max_per_source: int = 3):
    f.write(f"\n\n{'█' * 70}\n  HTML SCRAPER TESTS (Two-Phase)\n{'█' * 70}\n")

    for source in HTML_SOURCES:
        print(f"\n🔷 HTML: {source.name} → {source.url}")
        print(f"   listing: {source.article_selector}  |  content: {source.content_selector or 'auto'}")
        start = time.time()

        try:
            articles = await HTMLScraper(source).run()
            dur = round(time.time() - start, 2)
            full_count = sum(1 for a in articles if len(a.content or "") > 500)
            total_chars = sum(len(a.content or "") for a in articles)

            print(f"   ✅ {len(articles)} articles in {dur}s | full: {full_count}/{len(articles)} | {total_chars:,} chars")

            f.write(f"\n\n{'=' * 70}\n")
            f.write(f"  {source.name} | {len(articles)} articles | {dur}s\n")
            f.write(f"  Full content: {full_count}/{len(articles)} | Total: {total_chars:,} chars\n")

            for i, a in enumerate(articles[:max_per_source], 1):
                status = content_status(a.content)
                print(f"   {i}. [{status}] {a.title[:65]}  ({len(a.content or '')} chars)")
                write_article(f, i, a, full_content=True)

        except Exception as e:
            print(f"   ❌ FAILED: {e}")
            f.write(f"\n  {source.name} — ❌ ERROR: {e}\n")


async def test_playwright(f, max_per_source: int = 3):
    f.write(f"\n\n{'█' * 70}\n  PLAYWRIGHT SCRAPER TESTS (Two-Phase)\n{'█' * 70}\n")

    for source in PLAYWRIGHT_SOURCES:
        print(f"\n🟣 Playwright: {source.name} → {source.url}")
        print(f"   listing: {source.article_selector}  |  content: {source.content_selector or 'auto'}")
        start = time.time()

        try:
            articles = await PlaywrightScraper(source).run()
            dur = round(time.time() - start, 2)
            full_count = sum(1 for a in articles if len(a.content or "") > 500)
            total_chars = sum(len(a.content or "") for a in articles)

            print(f"   ✅ {len(articles)} articles in {dur}s | full: {full_count}/{len(articles)} | {total_chars:,} chars")

            f.write(f"\n\n{'=' * 70}\n")
            f.write(f"  {source.name} | {len(articles)} articles | {dur}s\n")
            f.write(f"  Full content: {full_count}/{len(articles)} | Total: {total_chars:,} chars\n")

            for i, a in enumerate(articles[:max_per_source], 1):
                status = content_status(a.content)
                print(f"   {i}. [{status}] {a.title[:65]}  ({len(a.content or '')} chars)")
                write_article(f, i, a, full_content=True)

        except Exception as e:
            print(f"   ❌ FAILED: {e}")
            f.write(f"\n  {source.name} — ❌ ERROR: {e}\n")


# ══════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════

async def main():
    args = [a.lower() for a in sys.argv[1:]]
    run_all = not args
    run_rss = run_all or "rss" in args
    run_html = run_all or "html" in args
    run_pw = run_all or "playwright" in args or "pw" in args

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = f"scraper_results_{timestamp}.txt"

    selected = ", ".join(filter(None, [
        "RSS" if run_rss else "",
        "HTML" if run_html else "",
        "Playwright" if run_pw else "",
    ]))

    print(f"{'═' * 70}")
    print(f"  SignalForge — Scraper Test Suite")
    print(f"  Output: {output_file}  |  Testing: {selected}")
    print(f"{'═' * 70}")

    total_start = time.time()

    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"{'═' * 70}\n")
        f.write(f"  SignalForge — Scraper Results | {datetime.now().isoformat()}\n")
        f.write(f"{'═' * 70}\n")

        if run_rss:        await test_rss(f)
        if run_html:       await test_html(f)
        if run_pw:         await test_playwright(f)

        total = round(time.time() - total_start, 2)
        f.write(f"\n\n{'█' * 70}\n  DONE — {total}s\n{'█' * 70}\n")

    print(f"\n{'═' * 70}")
    print(f"  ✅ Done in {total}s → {output_file}")
    print(f"{'═' * 70}")


if __name__ == "__main__":
    asyncio.run(main())