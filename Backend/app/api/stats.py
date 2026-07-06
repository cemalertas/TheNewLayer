"""/api/stats — dashboard counters."""

from datetime import datetime, time, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import StatsOut
from app.core.database import get_db
from app.models import Article, Source, StartupIdea, Trend
from app.services.cache import cache_get, cache_set

router = APIRouter(prefix="/api/stats", tags=["stats"])

STATS_CACHE_KEY = "api:stats"
STATS_CACHE_TTL = 120  # seconds


@router.get("", response_model=StatsOut)
async def get_stats(db: AsyncSession = Depends(get_db)):
    cached = await cache_get(STATS_CACHE_KEY)
    if cached is not None:
        return StatsOut(**cached)

    today_start = datetime.combine(
        datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc
    )

    async def count(query) -> int:
        return (await db.execute(query)).scalar_one()

    stats = StatsOut(
        articles_total=await count(select(func.count(Article.id))),
        articles_today=await count(
            select(func.count(Article.id)).where(Article.scraped_at >= today_start)
        ),
        articles_unclassified=await count(
            select(func.count(Article.id)).where(Article.is_classified.is_(False))
        ),
        sources_total=await count(select(func.count(Source.id))),
        sources_active=await count(
            select(func.count(Source.id)).where(Source.is_active.is_(True))
        ),
        trends_total=await count(select(func.count(Trend.id))),
        ideas_total=await count(select(func.count(StartupIdea.id))),
    )

    await cache_set(STATS_CACHE_KEY, stats.model_dump(), ttl=STATS_CACHE_TTL)
    return stats
