"""
live_arxiv_check.py — MANUAL live check of the RSS scraper against arXiv feeds
(not a unit test; hits the real network).

Note: arXiv publishes no announcements on weekends/US holidays, so feeds can
legitimately return 0 entries on those days.

Location: Backend/scripts/live_arxiv_check.py

arXiv RSS feeds are unique:
    - Titles are academic paper titles (long, technical)
    - Content is the abstract
    - Authors are listed in the feed
    - Papers have arXiv IDs (e.g. 2401.12345)
    - Multiple CS subcategories available

Usage:
    cd Backend
    python scripts/live_arxiv_check.py              # test all arXiv feeds
    python scripts/live_arxiv_check.py cs.AI        # only AI subcategory
    python scripts/live_arxiv_check.py cs.AI cs.LG  # multiple subcategories
"""

import asyncio
import sys
import os
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.scrapers.rss_scraper import RSSscraper


@dataclass
class MockSource:
    id: int
    name: str
    url: str
    feed_url: str
    article_selector: str = ""
    content_selector: Optional[str] = None
    scrape_method: str = "rss"
    category: str = "CS Theory"
    is_active: bool = True

    def __str__(self) -> str:
        return f"[RSS] {self.name}"


# ── arXiv CS subcategories ─────────────────────────────────────────
# Full list: https://arxiv.org/archive/cs
ARXIV_FEEDS = {
    "cs":      MockSource(id=1,  name="arXiv CS (all)",             url="https://arxiv.org/list/cs/new",      feed_url="https://arxiv.org/rss/cs",      category="CS Theory"),
    "cs.AI":   MockSource(id=2,  name="arXiv AI",                   url="https://arxiv.org/list/cs.AI/new",   feed_url="https://arxiv.org/rss/cs.AI",   category="AI/ML"),
    "cs.LG":   MockSource(id=3,  name="arXiv Machine Learning",     url="https://arxiv.org/list/cs.LG/new",   feed_url="https://arxiv.org/rss/cs.LG",   category="AI/ML"),
    "cs.CL":   MockSource(id=4,  name="arXiv Computation & Language",url="https://arxiv.org/list/cs.CL/new",  feed_url="https://arxiv.org/rss/cs.CL",   category="AI/ML"),
    "cs.CV":   MockSource(id=5,  name="arXiv Computer Vision",      url="https://arxiv.org/list/cs.CV/new",   feed_url="https://arxiv.org/rss/cs.CV",   category="AI/ML"),
    "cs.SE":   MockSource(id=6,  name="arXiv Software Engineering", url="https://arxiv.org/list/cs.SE/new",   feed_url="https://arxiv.org/rss/cs.SE",   category="Software Engineering"),
    "cs.CR":   MockSource(id=7,  name="arXiv Cryptography/Security",url="https://arxiv.org/list/cs.CR/new",   feed_url="https://arxiv.org/rss/cs.CR",   category="CS Theory"),
    "cs.DC":   MockSource(id=8,  name="arXiv Distributed Computing",url="https://arxiv.org/list/cs.DC/new",   feed_url="https://arxiv.org/rss/cs.DC",   category="Software Engineering"),
    "cs.AR":   MockSource(id=9,  name="arXiv Hardware Architecture", url="https://arxiv.org/list/cs.AR/new",  feed_url="https://arxiv.org/rss/cs.AR",   category="Embedded Systems"),
    "cs.RO":   MockSource(id=10, name="arXiv Robotics",             url="https://arxiv.org/list/cs.RO/new",   feed_url="https://arxiv.org/rss/cs.RO",   category="Embedded Systems"),
}


def print_article_detail(index: int, article, verbose: bool = False):
    """Print one article to console."""
    content_len = len(article.content or "")
    print(f"\n   {'─' * 60}")
    print(f"   #{index}")
    print(f"   Title:     {article.title}")
    print(f"   URL:       {article.url}")
    print(f"   Author:    {article.author or '—'}")
    print(f"   Published: {article.published_at or '—'}")
    print(f"   Abstract:  {content_len} chars")

    if verbose and article.content:
        # Show first 500 chars of abstract
        abstract = article.content[:500]
        print(f"\n   {abstract}")
        if content_len > 500:
            print(f"   ... [{content_len} chars total]")


def write_article(f, index: int, article):
    """Write one article to output file."""
    f.write(f"\n{'─' * 65}\n")
    f.write(f"  #{index}\n")
    f.write(f"  Title:     {article.title}\n")
    f.write(f"  URL:       {article.url}\n")
    f.write(f"  Author:    {article.author or '—'}\n")
    f.write(f"  Published: {article.published_at or '—'}\n")
    f.write(f"  Summary:   {(article.summary or '—')[:200]}\n")
    f.write(f"  Abstract Length: {len(article.content or '')} chars\n")
    f.write(f"\n  ── Abstract ──\n")
    f.write(f"  {article.content or '(empty)'}\n")


async def test_feed(source: MockSource, f, max_articles: int = 5, verbose: bool = True):
    """Test a single arXiv feed."""
    print(f"\n{'═' * 65}")
    print(f"  📄 {source.name}")
    print(f"     Feed: {source.feed_url}")
    print(f"{'═' * 65}")

    start = time.time()

    try:
        scraper = RSSscraper(source)
        articles = await scraper.run()
        dur = round(time.time() - start, 2)

        # Stats
        total = len(articles)
        with_abstract = sum(1 for a in articles if len(a.content or "") > 100)
        with_author = sum(1 for a in articles if a.author)
        avg_abstract = (
            sum(len(a.content or "") for a in articles) // max(total, 1)
        )

        print(f"\n   ✅ {total} papers in {dur}s")
        print(f"      With abstract: {with_abstract}/{total}")
        print(f"      With author:   {with_author}/{total}")
        print(f"      Avg abstract:  {avg_abstract} chars")

        # Write to file
        f.write(f"\n\n{'═' * 65}\n")
        f.write(f"  {source.name} | {source.feed_url}\n")
        f.write(f"  {total} papers | {dur}s\n")
        f.write(f"  With abstract: {with_abstract}/{total} | Avg: {avg_abstract} chars\n")
        f.write(f"{'═' * 65}\n")

        # Show articles
        for i, article in enumerate(articles[:max_articles], 1):
            print_article_detail(i, article, verbose=verbose)
            write_article(f, i, article)

        if total > max_articles:
            print(f"\n   ... and {total - max_articles} more (see output file)")

        return total, with_abstract, dur

    except Exception as e:
        dur = round(time.time() - start, 2)
        print(f"\n   ❌ FAILED after {dur}s: {e}")
        f.write(f"\n  {source.name} — ❌ ERROR: {e}\n")
        return 0, 0, dur


async def main():
    # ── Parse args ─────────────────────────────────────────────────
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    verbose = "--verbose" in sys.argv or "-v" in sys.argv
    max_articles = 5

    # Parse --max=N flag
    for arg in sys.argv[1:]:
        if arg.startswith("--max="):
            max_articles = int(arg.split("=")[1])

    # Select feeds
    if args:
        feeds = []
        for key in args:
            if key in ARXIV_FEEDS:
                feeds.append(ARXIV_FEEDS[key])
            else:
                print(f"   ⚠️  Unknown feed: {key}")
                print(f"       Available: {', '.join(ARXIV_FEEDS.keys())}")
                return
    else:
        # Default: test the two feeds from your init.sql
        feeds = [ARXIV_FEEDS["cs.AI"], ARXIV_FEEDS["cs.LG"]]

    # ── Output file ────────────────────────────────────────────────
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = f"arxiv_results_{timestamp}.txt"

    print(f"{'█' * 65}")
    print(f"  arXiv Scraper Test")
    print(f"  Feeds: {', '.join(f.name for f in feeds)}")
    print(f"  Output: {output_file}")
    print(f"  Showing: {max_articles} papers per feed")
    print(f"{'█' * 65}")

    total_start = time.time()
    total_papers = 0
    total_with_abstract = 0

    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"{'█' * 65}\n")
        f.write(f"  arXiv Scraper Test | {datetime.now().isoformat()}\n")
        f.write(f"{'█' * 65}\n")

        for source in feeds:
            papers, abstracts, _ = await test_feed(
                source, f, max_articles=max_articles, verbose=verbose
            )
            total_papers += papers
            total_with_abstract += abstracts

        total_dur = round(time.time() - total_start, 2)

        # ── Summary ────────────────────────────────────────────────
        f.write(f"\n\n{'█' * 65}\n")
        f.write(f"  SUMMARY\n")
        f.write(f"  Feeds tested: {len(feeds)}\n")
        f.write(f"  Total papers: {total_papers}\n")
        f.write(f"  With abstracts: {total_with_abstract}\n")
        f.write(f"  Total time: {total_dur}s\n")
        f.write(f"{'█' * 65}\n")

    print(f"\n{'█' * 65}")
    print(f"  ✅ Done in {total_dur}s")
    print(f"     {total_papers} papers total | {total_with_abstract} with abstracts")
    print(f"     📄 {output_file}")
    print(f"{'█' * 65}")


if __name__ == "__main__":
    asyncio.run(main())