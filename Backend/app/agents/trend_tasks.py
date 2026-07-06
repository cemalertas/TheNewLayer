"""
Trend detector agent — Phase 4, Agent 2 (spec.md §6).

Daily:
    1. fetch classified articles from the last 7 days that have embeddings
    2. greedy cosine clustering (settings.trend_cluster_threshold, clusters of 3+)
    3. LLM summarises each cluster into a named trend
    4. heat score = mean novelty × log2(article count + 1)
"""

import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete as sql_delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agents.prompts import DOMAINS, TREND_SYSTEM_PROMPT
from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import create_task_engine
from app.models import Article, Trend
from app.services.clustering import cluster_embeddings
from app.services.llm import complete_json, llm_available

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 7
TREND_TTL_DAYS = 7
MIN_CLUSTER_SIZE = 3
MAX_TRENDS_PER_RUN = 10
MAX_TITLES_IN_PROMPT = 15


def heat_score(novelty_scores: list[int], article_count: int) -> float:
    """Heat = average novelty amplified by cluster size (pure)."""
    if not novelty_scores or article_count <= 0:
        return 0.0
    mean_novelty = sum(novelty_scores) / len(novelty_scores)
    return round(mean_novelty * math.log2(article_count + 1), 2)


# A cluster covering this share of an existing trend's articles (or vice
# versa) is the same trend continuing, not a new one.
TREND_OVERLAP_THRESHOLD = 0.5


def overlap_coefficient(a: set, b: set) -> float:
    """Intersection over the smaller set (pure)."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


@celery_app.task(name="app.agents.trend_tasks.detect_trends")
def detect_trends() -> dict:
    return asyncio.run(_detect_trends())


async def _detect_trends() -> dict:
    if not llm_available():
        logger.info("detect_trends: no LLM key configured — skipping")
        return {"status": "no_llm", "trends": 0}

    cutoff = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)

    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            result = await session.execute(
                select(
                    Article.id,
                    Article.title,
                    Article.summary,
                    Article.novelty_score,
                    Article.embedding,
                )
                .where(
                    Article.is_classified.is_(True),
                    Article.embedding.is_not(None),
                    Article.scraped_at >= cutoff,
                )
                .order_by(Article.scraped_at.desc())
            )
            rows = result.fetchall()

            if len(rows) < MIN_CLUSTER_SIZE:
                logger.info(
                    f"detect_trends: only {len(rows)} embedded articles — skipping"
                )
                return {"status": "not_enough_articles", "trends": 0}

            clusters = cluster_embeddings(
                [row.embedding for row in rows],
                threshold=settings.trend_cluster_threshold,
                min_size=MIN_CLUSTER_SIZE,
            )[:MAX_TRENDS_PER_RUN]

            created = updated = 0
            now = datetime.now(timezone.utc)

            # Expired trends are dead weight — remove them so the trends
            # page only ever shows what is actually current
            expired = await session.execute(
                sql_delete(Trend).where(Trend.expires_at <= now)
            )
            if expired.rowcount:
                logger.info(f"detect_trends: removed {expired.rowcount} expired")

            # Running daily means most clusters are yesterday's trends with
            # a few new articles — refresh those instead of duplicating.
            active_trends = (
                (
                    await session.execute(
                        select(Trend).where(Trend.expires_at > now)
                    )
                )
                .scalars()
                .all()
            )

            for cluster in clusters:
                members = [rows[i] for i in cluster]

                member_ids = {m.id for m in members}
                existing = next(
                    (
                        t
                        for t in active_trends
                        if overlap_coefficient(
                            member_ids, set(t.article_ids or [])
                        )
                        >= TREND_OVERLAP_THRESHOLD
                    ),
                    None,
                )
                if existing is not None:
                    existing.article_ids = [m.id for m in members]
                    existing.heat_score = heat_score(
                        [m.novelty_score or 1 for m in members], len(members)
                    )
                    existing.expires_at = now + timedelta(days=TREND_TTL_DAYS)
                    updated += 1
                    continue
                titles = "\n".join(
                    f"- {m.title}: {(m.summary or '')[:200]}"
                    for m in members[:MAX_TITLES_IN_PROMPT]
                )

                try:
                    theme = await complete_json(
                        TREND_SYSTEM_PROMPT,
                        f"Cluster of {len(members)} recent articles:\n{titles}",
                    )
                except Exception as exc:
                    logger.warning(f"detect_trends: cluster summary failed: {exc}")
                    continue

                title = str(theme.get("title") or "").strip()[:255]
                if not title:
                    continue
                domain = theme.get("domain")
                if domain not in DOMAINS:
                    domain = None

                session.add(
                    Trend(
                        title=title,
                        description=str(theme.get("description") or "").strip() or None,
                        domain=domain,
                        article_ids=[m.id for m in members],
                        heat_score=heat_score(
                            [m.novelty_score or 1 for m in members], len(members)
                        ),
                        detected_at=now,
                        expires_at=now + timedelta(days=TREND_TTL_DAYS),
                    )
                )
                created += 1

            await session.commit()
            logger.info(
                f"detect_trends: {len(rows)} articles → "
                f"{len(clusters)} clusters → {created} new, {updated} refreshed"
            )
            return {
                "status": "done",
                "articles": len(rows),
                "trends": created,
                "refreshed": updated,
            }
    finally:
        await engine.dispose()
