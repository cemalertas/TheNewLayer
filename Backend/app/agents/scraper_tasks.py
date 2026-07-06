"""
Celery scraping tasks — Phase 3 of the pipeline.

    Beat (every N hours)
        └── scrape_all_sources          fan-out: one task per due source
                └── scrape_source        scrape → dedupe → save → classify

Every run is logged to the scrape_jobs audit table. A source that fails
5 runs in a row is deactivated (is_active=False).
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.celery_app import celery_app
from app.core.database import create_task_engine
from app.models import Article, ScrapeJob, Source
from app.scrapers import ScrapedArticle, get_scraper
from app.scrapers.extraction import to_utc

logger = logging.getLogger(__name__)

# Deactivate a source after this many consecutive failed runs
MAX_CONSECUTIVE_FAILURES = 5


def source_is_due(source: Source, now: datetime | None = None) -> bool:
    """A source is due when it has never been scraped, or its interval passed."""
    if source.last_scraped_at is None:
        return True
    now = now or datetime.now(timezone.utc)
    last = to_utc(source.last_scraped_at)
    return now - last >= timedelta(hours=source.scrape_interval_hours or 6)


def article_row(scraped: ScrapedArticle, source_id, now: datetime) -> dict:
    """Map a ScrapedArticle onto articles-table column values."""
    return {
        "url": scraped.url,
        "title": scraped.title[:1000],
        "content": scraped.content,
        "summary": scraped.summary,
        "author": (scraped.author or None) and scraped.author[:255],
        "published_at": to_utc(scraped.published_at),
        "scraped_at": now,
        "source_id": source_id,
        "image_url": scraped.image_url,
        "video_url": scraped.video_url,
        "is_classified": False,
    }


# ══════════════════════════════════════════════════════════════════
# Fan-out task (triggered by Beat)
# ══════════════════════════════════════════════════════════════════

@celery_app.task(name="app.agents.scraper_tasks.scrape_all_sources")
def scrape_all_sources() -> dict:
    """Queue a scrape_source task for every active source that is due."""
    return asyncio.run(_scrape_all_sources())


async def _scrape_all_sources() -> dict:
    engine = create_task_engine()
    try:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            result = await session.execute(
                select(Source).where(Source.is_active.is_(True))
            )
            sources = result.scalars().all()
    finally:
        await engine.dispose()

    due = [s for s in sources if source_is_due(s)]
    for source in due:
        scrape_source.delay(str(source.id))

    logger.info(f"scrape_all_sources: queued {len(due)}/{len(sources)} sources")
    return {"active": len(sources), "queued": len(due)}


# ══════════════════════════════════════════════════════════════════
# Per-source task
# ══════════════════════════════════════════════════════════════════

@celery_app.task(
    name="app.agents.scraper_tasks.scrape_source",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=60,          # 60s, 120s, 240s
    retry_kwargs={"max_retries": 3},
)
def scrape_source(self, source_id: str) -> dict:
    """Scrape one source, persist new articles, log the run."""
    return asyncio.run(_scrape_source(source_id))


async def _scrape_source(source_id: str) -> dict:
    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            source = await session.get(Source, source_id)
            if source is None:
                logger.warning(f"scrape_source: source {source_id} not found")
                return {"status": "not_found", "source_id": source_id}
            if not source.is_active:
                return {"status": "inactive", "source_id": source_id}

            # ── Open the audit-log entry ────────────────────────────
            job = ScrapeJob(
                source_id=source.id,
                status="running",
                started_at=datetime.now(timezone.utc),
            )
            session.add(job)
            await session.commit()

            try:
                scraped = await get_scraper(source).run()
                new_ids = await _save_new_articles(session, scraped, source.id)

                job.status = "done"
                job.articles_found = len(scraped)
                job.articles_new = len(new_ids)
                job.completed_at = datetime.now(timezone.utc)
                source.last_scraped_at = job.completed_at
                await session.commit()

                _queue_classification(new_ids)

                logger.info(
                    f"[{source.name}] {len(scraped)} scraped, {len(new_ids)} new"
                )
                return {
                    "status": "done",
                    "source": source.name,
                    "found": len(scraped),
                    "new": len(new_ids),
                }

            except Exception as exc:
                await session.rollback()
                job.status = "failed"
                job.error_message = str(exc)[:2000]
                job.completed_at = datetime.now(timezone.utc)
                await _deactivate_if_failing(session, source)
                await session.commit()
                raise
    finally:
        await engine.dispose()


async def _save_new_articles(session, scraped: list[ScrapedArticle], source_id) -> list:
    """Insert scraped articles, skipping URLs we already have.

    Uses ON CONFLICT DO NOTHING on the unique url column, so concurrent
    workers can never create duplicates.
    """
    now = datetime.now(timezone.utc)
    rows = [article_row(a, source_id, now) for a in scraped if a.url and a.title]
    if not rows:
        return []

    stmt = (
        pg_insert(Article)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[Article.url])
        .returning(Article.id)
    )
    result = await session.execute(stmt)
    return [row[0] for row in result.fetchall()]


async def _deactivate_if_failing(session, source: Source) -> None:
    """Disable a source after MAX_CONSECUTIVE_FAILURES failed runs in a row."""
    result = await session.execute(
        select(ScrapeJob.status)
        .where(ScrapeJob.source_id == source.id)
        .order_by(ScrapeJob.created_at.desc())
        .limit(MAX_CONSECUTIVE_FAILURES)
    )
    statuses = [row[0] for row in result.fetchall()]

    if (
        len(statuses) >= MAX_CONSECUTIVE_FAILURES
        and all(s == "failed" for s in statuses)
    ):
        source.is_active = False
        logger.error(
            f"[{source.name}] deactivated after "
            f"{MAX_CONSECUTIVE_FAILURES} consecutive failures"
        )


def _queue_classification(article_ids: list) -> None:
    """Fan out one classifier task per new article (Phase 4 agent)."""
    from app.agents.classifier_tasks import classify_article

    for article_id in article_ids:
        classify_article.delay(str(article_id))
