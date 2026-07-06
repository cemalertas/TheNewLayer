"""/api/ideas — startup ideas feed, detail, upvotes, on-demand generation."""

import asyncio
import time
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ArticleOut,
    IdeaCreateIn,
    IdeaDraftOut,
    IdeaFromArticlesIn,
    IdeaGenerateIn,
    IdeaOut,
    Page,
)
from app.core.database import get_db
from app.models import Article, StartupIdea
from app.services.embedding import embed_text
from app.services.idea_generation import generate_ideas_for_context
from app.services.llm import llm_available

router = APIRouter(prefix="/api/ideas", tags=["ideas"])

# ── Simple in-process rate limit for the expensive generate endpoint ──
GENERATE_COOLDOWN_SECONDS = 60
_last_generate_at: dict[str, float] = {}

RAG_ARTICLE_LIMIT = 12

# The full daily pipeline (ideas for every hot trend) is the most expensive
# call in the app — one at a time, with a cooldown.
RUN_DAILY_COOLDOWN_SECONDS = 120
_run_daily_lock = asyncio.Lock()
_last_run_daily_at = 0.0


@router.post("/run-daily", status_code=202)
async def run_idea_generation_now():
    """
    Run the daily idea-generation job synchronously (generate + critique
    for the hottest current trends). Runs in the API process because the
    Celery ai queue is routinely backed up behind classification tasks.
    """
    global _last_run_daily_at

    if not llm_available():
        raise HTTPException(
            status_code=503,
            detail="Idea generation is unavailable — no LLM API key configured",
        )
    if _run_daily_lock.locked():
        raise HTTPException(
            status_code=409, detail="Idea generation is already running"
        )
    if time.time() - _last_run_daily_at < RUN_DAILY_COOLDOWN_SECONDS:
        raise HTTPException(
            status_code=429,
            detail="Idea generation just ran — try again in a couple of minutes",
        )

    # Imported here so the API process doesn't need agent deps at startup
    from app.agents.idea_tasks import _generate_ideas

    async with _run_daily_lock:
        result = await _generate_ideas()
        _last_run_daily_at = time.time()
    return result


@router.get("", response_model=Page[IdeaOut])
async def list_ideas(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    difficulty: Optional[str] = Query(None, pattern="^(Low|Medium|High)$"),
    featured_only: bool = False,
    sort: str = Query("newest", pattern="^(newest|upvotes)$"),
    db: AsyncSession = Depends(get_db),
):
    query = select(StartupIdea)
    if difficulty:
        query = query.where(StartupIdea.difficulty == difficulty)
    if featured_only:
        query = query.where(StartupIdea.is_featured.is_(True))

    total = (
        await db.execute(select(func.count()).select_from(query.subquery()))
    ).scalar_one()

    order = (
        StartupIdea.upvotes.desc()
        if sort == "upvotes"
        else StartupIdea.created_at.desc()
    )
    result = await db.execute(
        query.order_by(order).offset((page - 1) * page_size).limit(page_size)
    )

    return Page(
        items=result.scalars().all(),
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.post("/generate", response_model=list[IdeaOut], status_code=201)
async def generate_ideas_on_demand(
    body: IdeaGenerateIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    On-demand idea generation (spec §9): the user supplies a topic and
    optional constraints; RAG pulls relevant recent articles, then the
    generate → self-critique pipeline runs and survivors are saved.
    """
    if not llm_available():
        raise HTTPException(
            status_code=503,
            detail="Idea generation is unavailable — no LLM API key configured",
        )

    # ── Rate limit: one generation per client per minute ────────────
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    last = _last_generate_at.get(client_ip)
    if last is not None and now - last < GENERATE_COOLDOWN_SECONDS:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limited — try again in "
            f"{int(GENERATE_COOLDOWN_SECONDS - (now - last))}s",
        )
    _last_generate_at[client_ip] = now

    # ── RAG: find recent articles relevant to the topic ─────────────
    articles = await _relevant_articles(db, body.topic)

    lines = [f"Topic requested by the user: {body.topic}"]
    if body.constraints:
        lines.append(f"User constraints: {body.constraints}")
    if articles:
        lines.append("")
        lines.append("Relevant recent articles:")
        lines += [f"- {a.title}: {(a.summary or '')[:200]}" for a in articles]
    context = "\n".join(lines)

    try:
        survivors = await generate_ideas_for_context(context)
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Idea generation failed: {exc}"
        ) from exc

    saved = [
        StartupIdea(**idea, source_article_ids=[a.id for a in articles] or None)
        for idea in survivors
    ]
    db.add_all(saved)
    await db.commit()
    for idea in saved:
        await db.refresh(idea)
    return saved


@router.post("/generate-from-articles", response_model=list[IdeaDraftOut])
async def generate_ideas_from_articles(
    body: IdeaFromArticlesIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Generate idea drafts from a hand-picked set of articles (the combine
    page). Drafts are NOT persisted — the user reviews them and saves the
    ones worth keeping via POST /api/ideas.
    """
    if not llm_available():
        raise HTTPException(
            status_code=503,
            detail="Idea generation is unavailable — no LLM API key configured",
        )

    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    last = _last_generate_at.get(client_ip)
    if last is not None and now - last < GENERATE_COOLDOWN_SECONDS:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limited — try again in "
            f"{int(GENERATE_COOLDOWN_SECONDS - (now - last))}s",
        )
    _last_generate_at[client_ip] = now

    result = await db.execute(
        select(Article).where(Article.id.in_(body.article_ids))
    )
    articles = list(result.scalars().all())
    if len(articles) < 2:
        raise HTTPException(
            status_code=404, detail="Fewer than 2 of those articles exist"
        )

    lines = [
        f"The user hand-picked these {len(articles)} related articles and "
        "wants startup ideas grounded in their COMBINATION:",
        "",
    ]
    lines += [f"- {a.title}: {(a.summary or '')[:250]}" for a in articles]
    context = "\n".join(lines)

    try:
        survivors = await generate_ideas_for_context(context)
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Idea generation failed: {exc}"
        ) from exc

    return [
        {**draft, "source_article_ids": [a.id for a in articles]}
        for draft in survivors
    ]


@router.post("", response_model=IdeaOut, status_code=201)
async def create_idea(body: IdeaCreateIn, db: AsyncSession = Depends(get_db)):
    """Persist a reviewed idea draft. Same-titled ideas dedupe to the
    existing row instead of creating a copy."""
    existing = (
        await db.execute(
            select(StartupIdea).where(
                func.lower(StartupIdea.title) == body.title.strip().lower()
            )
        )
    ).scalars().first()
    if existing is not None:
        return existing

    idea = StartupIdea(**body.model_dump())
    db.add(idea)
    await db.commit()
    await db.refresh(idea)
    return idea


async def _relevant_articles(db: AsyncSession, topic: str) -> list[Article]:
    """Semantic match when embeddings exist, else keyword match."""
    topic_embedding = await embed_text(topic)
    if topic_embedding is not None:
        result = await db.execute(
            select(Article)
            .where(Article.embedding.is_not(None))
            .order_by(Article.embedding.cosine_distance(topic_embedding))
            .limit(RAG_ARTICLE_LIMIT)
        )
        articles = list(result.scalars().all())
        if articles:
            return articles

    pattern = f"%{topic}%"
    result = await db.execute(
        select(Article)
        .where(or_(Article.title.ilike(pattern), Article.summary.ilike(pattern)))
        .order_by(Article.scraped_at.desc())
        .limit(RAG_ARTICLE_LIMIT)
    )
    return list(result.scalars().all())


@router.get("/{idea_id}", response_model=IdeaOut)
async def get_idea(idea_id: UUID, db: AsyncSession = Depends(get_db)):
    idea = await db.get(StartupIdea, idea_id)
    if idea is None:
        raise HTTPException(status_code=404, detail="Idea not found")
    return idea


@router.get("/{idea_id}/articles", response_model=list[ArticleOut])
async def get_idea_articles(idea_id: UUID, db: AsyncSession = Depends(get_db)):
    """The source articles that inspired an idea."""
    idea = await db.get(StartupIdea, idea_id)
    if idea is None:
        raise HTTPException(status_code=404, detail="Idea not found")
    if not idea.source_article_ids:
        return []

    result = await db.execute(
        select(Article).where(Article.id.in_(idea.source_article_ids))
    )
    return result.scalars().all()


@router.delete("/{idea_id}", status_code=204)
async def delete_idea(idea_id: UUID, db: AsyncSession = Depends(get_db)):
    """Remove an idea the user doesn't want to keep."""
    idea = await db.get(StartupIdea, idea_id)
    if idea is None:
        raise HTTPException(status_code=404, detail="Idea not found")
    await db.delete(idea)
    await db.commit()


@router.post("/{idea_id}/upvote", response_model=IdeaOut)
async def upvote_idea(idea_id: UUID, db: AsyncSession = Depends(get_db)):
    idea = await db.get(StartupIdea, idea_id)
    if idea is None:
        raise HTTPException(status_code=404, detail="Idea not found")

    idea.upvotes += 1
    await db.commit()
    await db.refresh(idea)
    return idea
