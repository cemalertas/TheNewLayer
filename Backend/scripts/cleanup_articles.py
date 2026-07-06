"""
cleanup_articles.py — one-off maintenance for the articles table after a
source-list overhaul (needs the database up; run inside the api container
or with DATABASE_URL pointing at it).

Actions:
    --purge-inactive        delete articles belonging to deactivated sources
                            (e.g. the ops/geopolitics defense outlets removed
                            from thenewlayer_sources.txt)
    --reclassify CATEGORY   mark articles of sources in CATEGORY unclassified
                            so the hourly backfill re-runs them against the
                            current domain enum (e.g. "Defense Tech")

Dry-run by default — add --yes to apply.

Usage:
    docker compose exec api python scripts/cleanup_articles.py --purge-inactive
    docker compose exec api python scripts/cleanup_articles.py --purge-inactive --yes
    docker compose exec api python scripts/cleanup_articles.py --reclassify "Defense Tech" --yes
"""

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import create_task_engine
from app.models import Article, Source


async def purge_inactive(session, apply: bool) -> None:
    inactive_ids = select(Source.id).where(Source.is_active.is_(False))
    count = (
        await session.execute(
            select(func.count())
            .select_from(Article)
            .where(Article.source_id.in_(inactive_ids))
        )
    ).scalar_one()

    if not apply:
        print(f"[dry-run] would delete {count} articles from inactive sources")
        return

    await session.execute(
        delete(Article).where(Article.source_id.in_(inactive_ids))
    )
    await session.commit()
    print(f"deleted {count} articles from inactive sources")


async def reclassify_category(session, category: str, apply: bool) -> None:
    source_ids = select(Source.id).where(Source.category == category)
    count = (
        await session.execute(
            select(func.count())
            .select_from(Article)
            .where(Article.source_id.in_(source_ids))
        )
    ).scalar_one()

    if not apply:
        print(
            f"[dry-run] would mark {count} articles of {category!r} sources "
            "for reclassification"
        )
        return

    await session.execute(
        update(Article)
        .where(Article.source_id.in_(source_ids))
        .values(is_classified=False, domain=None, tags=None)
    )
    await session.commit()
    print(
        f"marked {count} articles of {category!r} sources unclassified — "
        "the hourly classify-backfill will pick them up"
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--purge-inactive", action="store_true")
    parser.add_argument("--reclassify", metavar="CATEGORY")
    parser.add_argument("--yes", action="store_true", help="apply (default dry-run)")
    args = parser.parse_args()

    if not args.purge_inactive and not args.reclassify:
        parser.error("nothing to do — pass --purge-inactive and/or --reclassify")

    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            if args.purge_inactive:
                await purge_inactive(session, apply=args.yes)
            if args.reclassify:
                await reclassify_category(session, args.reclassify, apply=args.yes)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
