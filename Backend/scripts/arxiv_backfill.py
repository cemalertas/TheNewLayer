"""
arxiv_backfill.py — harvest historical arXiv papers via the official API.

The RSS feeds only carry each day's announcements, so building an archive
needs the export API (https://info.arxiv.org/help/api/). This script pulls
up to N months of submissions per category and inserts them as articles:

    - url            https://arxiv.org/abs/<id> (version suffix stripped so
                     it dedups against RSS-scraped entries)
    - summary        the abstract (papers arrive pre-summarized — no LLM cost)
    - content        the abstract as well
    - domain         mapped from the category (cs.AI → AI/ML, …)
    - tags           arXiv category codes
    - scraped_at     the submission date, so 50k backfilled papers sort into
                     history instead of burying the live news feed
    - is_classified  True (nothing left for the LLM backfill to do)
    - embedding      computed locally (free) unless --no-embed

Respects the API's requested 3-second pause between calls. Reruns are safe:
ON CONFLICT DO NOTHING on the unique url column.

Usage (inside the backend container):
    python scripts/arxiv_backfill.py --months 12
    python scripts/arxiv_backfill.py --categories cs.AI,cs.LG --months 3
    python scripts/arxiv_backfill.py --months 1 --per-month 50   # small test
"""

import argparse
import asyncio
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import feedparser
import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import create_task_engine
from app.models import Article, Source
from app.services.embedding import embed_text

API_URL = "https://export.arxiv.org/api/query"
API_DELAY_S = 4.0  # arXiv asks for ≥3s between requests
PAGE_SIZE = 200
MAX_PAGE_RETRIES = 6
RATE_LIMIT_WAIT_S = 30  # base wait when arXiv answers 429/503

CATEGORY_DOMAIN = {
    "cs.AI": "AI/ML",
    "cs.LG": "AI/ML",
    "cs.CL": "AI/ML",
    "cs.CV": "AI/ML",
    "cs.DS": "CS Theory",
    "cs.CR": "CS Theory",
    "cs.DC": "CS Theory",
}
DEFAULT_CATEGORIES = list(CATEGORY_DOMAIN)


def normalize_url(entry_id: str) -> str:
    """http://arxiv.org/abs/2401.12345v2 → https://arxiv.org/abs/2401.12345"""
    url = entry_id.replace("http://", "https://")
    return re.sub(r"v\d+$", "", url)


def parse_entry(entry, category: str, source_id) -> dict | None:
    """One Atom entry → articles row values (None if unusable)."""
    url = normalize_url(getattr(entry, "id", "") or "")
    title = re.sub(r"\s+", " ", getattr(entry, "title", "") or "").strip()
    abstract = re.sub(r"\s+", " ", getattr(entry, "summary", "") or "").strip()
    if not url or not title:
        return None

    published = None
    if getattr(entry, "published_parsed", None):
        published = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)

    authors = [a.get("name", "") for a in getattr(entry, "authors", [])]
    authors = [a for a in authors if a]
    author = ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")

    tags = [t.get("term", "") for t in getattr(entry, "tags", [])]
    tags = [t for t in tags if re.fullmatch(r"[a-z-]+\.[A-Z]{2}", t or "")][:5]

    now = datetime.now(timezone.utc)
    when = published or now
    return {
        "source_id": source_id,
        "url": url,
        "title": title[:1000],
        "content": abstract or None,
        "summary": abstract or None,
        "author": author[:255] or None,
        "published_at": published,
        # Historical papers sort into history, not today's feed
        "scraped_at": when,
        "domain": CATEGORY_DOMAIN.get(category, "CS Theory"),
        "tags": tags or [category],
        "novelty_score": None,
        "commercial_potential": None,
        "is_classified": True,
    }


async def fetch_page(client: httpx.AsyncClient, category: str,
                     start_dt: datetime, end_dt: datetime, offset: int):
    """One API page for a category+month window. Returns (entries, total)."""
    window = (
        f"submittedDate:[{start_dt:%Y%m%d%H%M} TO {end_dt:%Y%m%d%H%M}]"
    )
    params = {
        "search_query": f"cat:{category} AND {window}",
        "start": offset,
        "max_results": PAGE_SIZE,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    last_exc: Exception | None = None
    for attempt in range(MAX_PAGE_RETRIES):
        try:
            resp = await client.get(API_URL, params=params, timeout=60)
            if resp.status_code in (429, 503):
                # arXiv burst-limits even polite clients — wait it out
                retry_after = resp.headers.get("Retry-After")
                wait = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else RATE_LIMIT_WAIT_S * (attempt + 1)
                )
                print(f"  rate-limited, waiting {wait:.0f}s…", flush=True)
                await asyncio.sleep(wait)
                last_exc = RuntimeError(f"HTTP {resp.status_code}")
                continue
            resp.raise_for_status()
            feed = feedparser.parse(resp.text)
            total = int(
                getattr(feed.feed, "opensearch_totalresults", 0) or 0
            )
            return feed.entries, total
        except Exception as exc:  # transient API hiccups are common
            last_exc = exc
            await asyncio.sleep(API_DELAY_S * (attempt + 2))
    raise RuntimeError(
        f"arXiv API failed after {MAX_PAGE_RETRIES} tries: {last_exc}"
    )


async def insert_rows(session, rows: list[dict]) -> list[tuple]:
    """Insert, skipping known urls. Returns (id, url) of NEW rows only."""
    if not rows:
        return []
    stmt = (
        pg_insert(Article)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[Article.url])
        .returning(Article.id, Article.url)
    )
    result = await session.execute(stmt)
    await session.commit()
    return list(result.fetchall())


async def embed_new(session, new_rows: list[tuple], by_url: dict) -> int:
    """Locally embed title+abstract for freshly inserted rows."""
    done = 0
    for article_id, url in new_rows:
        row = by_url.get(url)
        if row is None:
            continue
        text = f"{row['title']}\n\n{row['summary'] or ''}"
        vector = await embed_text(text)
        if vector is None:
            continue
        await session.execute(
            update(Article)
            .where(Article.id == article_id)
            .values(embedding=vector)
        )
        done += 1
    await session.commit()
    return done


def month_windows(months: int) -> list[tuple[datetime, datetime]]:
    """Most-recent-first list of ~30-day windows covering the span."""
    end = datetime.now(timezone.utc)
    windows = []
    for _ in range(months):
        start = end - timedelta(days=30)
        windows.append((start, end))
        end = start
    return windows


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--categories", default=",".join(DEFAULT_CATEGORIES),
        help="comma-separated arXiv categories",
    )
    parser.add_argument("--months", type=int, default=12)
    parser.add_argument(
        "--per-month", type=int, default=1000,
        help="max papers per category per month window (newest first)",
    )
    parser.add_argument("--no-embed", action="store_true")
    args = parser.parse_args()

    categories = [c.strip() for c in args.categories.split(",") if c.strip()]

    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    grand_new = grand_embedded = 0

    try:
        # Link each category to its seeded RSS source (for the dashboard)
        async with session_factory() as session:
            source_ids = {}
            for cat in categories:
                sid = (
                    await session.execute(
                        select(Source.id).where(
                            Source.feed_url.ilike(f"%/rss/{cat}")
                        )
                    )
                ).scalar_one_or_none()
                source_ids[cat] = sid

        async with httpx.AsyncClient(
            headers={"User-Agent": "TheNewLayer/1.0 (article archive)"}
        ) as client:
            skipped: list[str] = []
            for cat in categories:
                for start_dt, end_dt in month_windows(args.months):
                    label = f"{cat} {start_dt:%Y-%m-%d}..{end_dt:%Y-%m-%d}"
                    fetched, offset, total = [], 0, None
                    try:
                        while offset < args.per_month:
                            entries, total = await fetch_page(
                                client, cat, start_dt, end_dt, offset
                            )
                            if not entries:
                                break
                            fetched.extend(entries)
                            offset += len(entries)
                            if offset >= total:
                                break
                            await asyncio.sleep(API_DELAY_S)
                    except RuntimeError as exc:
                        # Keep whatever pages we got; note the gap and move on
                        skipped.append(label)
                        print(f"SKIPPED {label}: {exc}", flush=True)

                    rows, by_url = [], {}
                    for entry in fetched[: args.per_month]:
                        row = parse_entry(entry, cat, source_ids.get(cat))
                        if row and row["url"] not in by_url:
                            rows.append(row)
                            by_url[row["url"]] = row

                    async with session_factory() as session:
                        new_rows = await insert_rows(session, rows)
                        embedded = 0
                        if new_rows and not args.no_embed:
                            embedded = await embed_new(
                                session, new_rows, by_url
                            )

                    grand_new += len(new_rows)
                    grand_embedded += embedded
                    print(
                        f"{label}: available={total} fetched={len(rows)} "
                        f"new={len(new_rows)} embedded={embedded}",
                        flush=True,
                    )
                    await asyncio.sleep(API_DELAY_S)
    finally:
        await engine.dispose()

    print(f"DONE: inserted {grand_new} papers, embedded {grand_embedded}")
    if skipped:
        print(
            f"{len(skipped)} window(s) hit persistent rate limits — "
            "rerun the same command later to fill them (dedup is safe):"
        )
        for label in skipped:
            print(f"  {label}")


if __name__ == "__main__":
    asyncio.run(main())
