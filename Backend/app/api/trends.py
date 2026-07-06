"""/api/trends — trending topics."""

import asyncio
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ArticleOut, Page, TrendOut
from app.core.database import get_db
from app.models import Article, Trend

router = APIRouter(prefix="/api/trends", tags=["trends"])

# Trend detection is expensive (embeddings scan + one LLM call per new
# cluster) — one run at a time, with a cooldown between runs.
DETECT_COOLDOWN_SECONDS = 120
_detect_lock = asyncio.Lock()
_last_detect_at = 0.0


@router.post("/detect", status_code=202)
async def detect_trends_now():
    """
    Run trend detection synchronously (the daily job, on demand).

    Runs in the API process rather than the Celery ai queue, which is
    routinely backed up behind rate-limited classification tasks.
    """
    global _last_detect_at

    from app.services.llm import llm_available

    if not llm_available():
        raise HTTPException(
            status_code=503,
            detail="Trend detection is unavailable — no LLM API key configured",
        )
    if _detect_lock.locked():
        raise HTTPException(
            status_code=409, detail="Trend detection is already running"
        )
    if time.time() - _last_detect_at < DETECT_COOLDOWN_SECONDS:
        raise HTTPException(
            status_code=429,
            detail="Trend detection just ran — try again in a couple of minutes",
        )

    # Imported here so the API process doesn't need agent deps at startup
    from app.agents.trend_tasks import _detect_trends

    async with _detect_lock:
        result = await _detect_trends()
        _last_detect_at = time.time()
    return result


@router.get("", response_model=Page[TrendOut])
async def list_trends(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Current trends, hottest first."""
    total = (
        await db.execute(select(func.count(Trend.id)))
    ).scalar_one()

    result = await db.execute(
        select(Trend)
        .order_by(Trend.heat_score.desc(), Trend.detected_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )

    return Page(
        items=result.scalars().all(),
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.get("/{trend_id}", response_model=TrendOut)
async def get_trend(trend_id: UUID, db: AsyncSession = Depends(get_db)):
    trend = await db.get(Trend, trend_id)
    if trend is None:
        raise HTTPException(status_code=404, detail="Trend not found")
    return trend


@router.get("/{trend_id}/articles", response_model=list[ArticleOut])
async def get_trend_articles(trend_id: UUID, db: AsyncSession = Depends(get_db)):
    """All articles that belong to a trend cluster."""
    trend = await db.get(Trend, trend_id)
    if trend is None:
        raise HTTPException(status_code=404, detail="Trend not found")
    if not trend.article_ids:
        return []

    result = await db.execute(
        select(Article).where(Article.id.in_(trend.article_ids))
    )
    return result.scalars().all()
