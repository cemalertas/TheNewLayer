"""/api/sources — source listing + manual scrape trigger."""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import Page, ScrapeQueuedOut, SourceOut
from app.core.database import get_db
from app.models import Source

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("", response_model=Page[SourceOut])
async def list_sources(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    category: Optional[str] = None,
    active_only: bool = False,
    db: AsyncSession = Depends(get_db),
):
    query = select(Source)
    if category:
        query = query.where(Source.category == category)
    if active_only:
        query = query.where(Source.is_active.is_(True))

    total = (
        await db.execute(select(func.count()).select_from(query.subquery()))
    ).scalar_one()

    result = await db.execute(
        query.order_by(Source.name)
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


@router.post("/{source_id}/scrape", response_model=ScrapeQueuedOut, status_code=202)
async def trigger_scrape(source_id: UUID, db: AsyncSession = Depends(get_db)):
    """Manually queue a scrape run for one source."""
    source = await db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    # Imported here so the API process doesn't need scraper deps at startup
    from app.agents.scraper_tasks import scrape_source

    task = scrape_source.delay(str(source_id))
    return ScrapeQueuedOut(queued=True, source_id=source_id, task_id=task.id)
