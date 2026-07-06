"""
Startup idea generator agent — Phase 4, Agent 3 + Phase 7 weekly digest.

generate_ideas (daily, after detect_trends):
    top fresh trends → 3 candidates each → self-critique → keep 7+ → save

select_weekly_featured (Mondays):
    flag the week's top ideas as featured for the homepage
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.celery_app import celery_app
from app.core.database import create_task_engine
from app.models import Article, StartupIdea, Trend
from app.services.idea_generation import generate_ideas_for_context
from app.services.llm import llm_available

logger = logging.getLogger(__name__)

TRENDS_PER_RUN = 5          # LLM-call budget: 2 calls per trend
TREND_LOOKBACK_DAYS = 7
FEATURED_COUNT = 5
FEATURED_LOOKBACK_DAYS = 7


@celery_app.task(name="app.agents.idea_tasks.generate_ideas")
def generate_ideas() -> dict:
    return asyncio.run(_generate_ideas())


async def _generate_ideas() -> dict:
    if not llm_available():
        logger.info("generate_ideas: no LLM key configured — skipping")
        return {"status": "no_llm", "ideas": 0}

    cutoff = datetime.now(timezone.utc) - timedelta(days=TREND_LOOKBACK_DAYS)

    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            result = await session.execute(
                select(Trend)
                .where(Trend.detected_at >= cutoff)
                .order_by(Trend.heat_score.desc())
                .limit(TRENDS_PER_RUN)
            )
            trends = result.scalars().all()

            if not trends:
                logger.info("generate_ideas: no recent trends — skipping")
                return {"status": "no_trends", "ideas": 0}

            created = 0
            for trend in trends:
                context = await _trend_context(session, trend)
                try:
                    survivors = await generate_ideas_for_context(context)
                except Exception as exc:
                    logger.warning(
                        f"generate_ideas: trend {trend.title!r} failed: {exc}"
                    )
                    continue

                for idea in survivors:
                    session.add(
                        StartupIdea(
                            **idea,
                            trend_id=trend.id,
                            source_article_ids=trend.article_ids,
                        )
                    )
                    created += 1

            await session.commit()
            logger.info(
                f"generate_ideas: {len(trends)} trends → {created} ideas saved"
            )
            return {"status": "done", "trends": len(trends), "ideas": created}
    finally:
        await engine.dispose()


async def _trend_context(session, trend: Trend) -> str:
    """Build the LLM context: trend info + the articles behind it."""
    lines = [
        f"Trend: {trend.title}",
        f"Description: {trend.description or 'n/a'}",
        f"Domain: {trend.domain or 'n/a'}",
        "",
        "Recent articles behind this trend:",
    ]
    if trend.article_ids:
        result = await session.execute(
            select(Article.title, Article.summary)
            .where(Article.id.in_(trend.article_ids))
            .limit(10)
        )
        for title, summary in result.fetchall():
            lines.append(f"- {title}: {(summary or '')[:200]}")
    return "\n".join(lines)


@celery_app.task(name="app.agents.idea_tasks.select_weekly_featured")
def select_weekly_featured() -> dict:
    return asyncio.run(_select_weekly_featured())


async def _select_weekly_featured() -> dict:
    cutoff = datetime.now(timezone.utc) - timedelta(days=FEATURED_LOOKBACK_DAYS)

    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            # Clear last week's selection
            await session.execute(
                update(StartupIdea)
                .where(StartupIdea.is_featured.is_(True))
                .values(is_featured=False)
            )

            result = await session.execute(
                select(StartupIdea.id)
                .where(StartupIdea.created_at >= cutoff)
                .order_by(
                    StartupIdea.upvotes.desc(), StartupIdea.created_at.desc()
                )
                .limit(FEATURED_COUNT)
            )
            ids = [row[0] for row in result.fetchall()]

            if ids:
                await session.execute(
                    update(StartupIdea)
                    .where(StartupIdea.id.in_(ids))
                    .values(is_featured=True)
                )
            await session.commit()

            logger.info(f"select_weekly_featured: featured {len(ids)} ideas")
            return {"status": "done", "featured": len(ids)}
    finally:
        await engine.dispose()
