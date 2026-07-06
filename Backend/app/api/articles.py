"""/api/articles — feed, detail, search, and content endpoints."""

import re
from typing import Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ArticleDetailOut, ArticleOut, Page
from app.core.database import get_db
from app.models import Article
from app.services.embedding import embed_text

router = APIRouter(prefix="/api/articles", tags=["articles"])

_ARXIV_ABS = re.compile(r"arxiv\.org/abs/([\w.\-/]+)$", re.IGNORECASE)

FETCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


def _full_text_candidates(url: str) -> list[str]:
    """Where to look for an article's full text, best first.

    arXiv abstract pages only carry the abstract; the paper body lives on
    the HTML rendering (arxiv.org/html/<id>, with ar5iv as fallback for
    papers the native renderer doesn't cover)."""
    m = _ARXIV_ABS.search(url)
    if m:
        paper_id = m.group(1)
        return [
            f"https://arxiv.org/html/{paper_id}",
            f"https://ar5iv.labs.arxiv.org/html/{paper_id}",
        ]
    return [url]


@router.get("", response_model=Page[ArticleOut])
async def list_articles(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    domain: Optional[str] = None,
    tag: Optional[str] = None,
    source_id: Optional[UUID] = None,
    content: Optional[str] = Query(None, pattern="^(news|papers)$"),
    db: AsyncSession = Depends(get_db),
):
    """Paginated article feed, newest first. Filter by domain, tag, source,
    or content type (papers = arXiv, news = everything else)."""
    query = select(Article)
    if domain:
        query = query.where(Article.domain == domain)
    if tag:
        query = query.where(Article.tags.any(tag))
    if source_id:
        query = query.where(Article.source_id == source_id)
    if content == "papers":
        query = query.where(Article.url.ilike("%arxiv.org%"))
    elif content == "news":
        query = query.where(~Article.url.ilike("%arxiv.org%"))

    total = (
        await db.execute(select(func.count()).select_from(query.subquery()))
    ).scalar_one()

    result = await db.execute(
        query.order_by(Article.scraped_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = result.scalars().all()

    return Page(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.get("/search", response_model=Page[ArticleOut])
async def search_articles(
    q: str = Query(..., min_length=2, max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """
    Semantic article search over pgvector embeddings, with keyword
    (ILIKE) fallback when embeddings are unavailable — no OpenAI key,
    or nothing classified yet.
    """
    query_embedding = await embed_text(q)

    if query_embedding is not None:
        base = select(Article).where(Article.embedding.is_not(None))
        total = (
            await db.execute(select(func.count()).select_from(base.subquery()))
        ).scalar_one()

        if total > 0:
            result = await db.execute(
                base.order_by(Article.embedding.cosine_distance(query_embedding))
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

    # ── Keyword fallback ────────────────────────────────────────────
    pattern = f"%{q}%"
    query = select(Article).where(
        or_(
            Article.title.ilike(pattern),
            Article.summary.ilike(pattern),
            Article.content.ilike(pattern),
        )
    )

    total = (
        await db.execute(select(func.count()).select_from(query.subquery()))
    ).scalar_one()

    result = await db.execute(
        query.order_by(Article.scraped_at.desc())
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


@router.get("/{article_id}", response_model=ArticleDetailOut)
async def get_article(article_id: UUID, db: AsyncSession = Depends(get_db)):
    article = await db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    return article


@router.post("/{article_id}/fetch-content", response_model=ArticleDetailOut)
async def fetch_article_content(
    article_id: UUID, db: AsyncSession = Depends(get_db)
):
    """
    Fetch and store an article's full text on demand.

    Backfilled arXiv papers only carry the abstract; opening one triggers
    this endpoint, which pulls the paper's HTML rendering and stores the
    body. Works for thin news articles too (re-fetches the source page).
    Idempotent: keeps the longest content seen.
    """
    article = await db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    from bs4 import BeautifulSoup

    from app.scrapers import extraction

    existing_len = len(article.content or "")
    async with httpx.AsyncClient(
        follow_redirects=True, headers=FETCH_HEADERS, timeout=30.0
    ) as client:
        for candidate in _full_text_candidates(article.url):
            try:
                resp = await client.get(candidate)
                if resp.status_code != 200:
                    continue
                if "html" not in resp.headers.get("content-type", "html"):
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")

                # arXiv HTML uses page-relative figure paths, so the
                # base must end with a slash to resolve correctly
                base = str(resp.url)
                if "/html/" in base and not base.endswith("/"):
                    base += "/"

                # Media first — extract_body() strips <figure>/<iframe>
                # from the soup while cleaning
                figures = extraction.extract_figures(soup, base)
                image = extraction.extract_image(soup, base)
                video = extraction.extract_video(soup, base)
                body = extraction.extract_body(soup)

                # Store when we got a real body that improves the article:
                # longer text, or the same text but no figures saved yet
                if len(body) > 500 and (
                    len(body) > existing_len or not article.images
                ):
                    if len(body) > existing_len:
                        article.content = body
                    if figures:
                        article.images = figures
                    if not article.image_url:
                        article.image_url = image or (
                            figures[0] if figures else None
                        )
                    if not article.video_url:
                        article.video_url = video
                    await db.commit()
                    await db.refresh(article)
                    break
            except httpx.HTTPError:
                continue

    return article


@router.post("/{article_id}/summarize", response_model=ArticleDetailOut)
async def summarize_article(article_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Classify + summarize one article on demand, synchronously.

    The background classifier is rate-limited to fit Groq's free tier, so a
    freshly scraped article can sit unsummarized for hours; this endpoint lets
    the detail view produce the summary the moment the user opens the article.
    No-op if the article already has a summary.
    """
    article = await db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    # No-op only when a REAL summary exists — feeds like Slashdot ship the
    # whole post as their description, which the scraper stores as summary;
    # that raw wall of text (very long / same as content) must be replaced.
    has_real_summary = (
        article.summary
        and len(article.summary) <= 600
        and article.summary.strip() != (article.content or "").strip()
    )
    if article.is_classified and has_real_summary:
        return article

    from app.services.llm import complete_json, llm_available

    if not llm_available():
        raise HTTPException(
            status_code=503,
            detail="Summarization is unavailable — no LLM API key configured",
        )

    # Imported here so the API process doesn't need agent deps at startup
    from app.agents.classifier_tasks import (
        CLASSIFY_MAX_TOKENS,
        CONTENT_TRUNCATE_CHARS,
        validate_classification,
    )
    from app.agents.prompts import CLASSIFIER_SYSTEM_PROMPT

    body = (article.content or article.summary or "")[:CONTENT_TRUNCATE_CHARS]
    try:
        # fast=False: the interactive path uses the big model's separate
        # rate budget, so the background classify backfill exhausting the
        # fast model's daily tokens can't block a user who just opened
        # an article
        raw = await complete_json(
            CLASSIFIER_SYSTEM_PROMPT,
            f"Title: {article.title}\n\nContent:\n{body}",
            max_tokens=CLASSIFY_MAX_TOKENS,
            fast=False,
        )
        result = validate_classification(raw)
    except Exception as exc:  # LLM/provider errors → clean 502, not a 500
        raise HTTPException(
            status_code=502, detail=f"Summarization failed: {exc}"
        ) from exc

    article.domain = result["domain"]
    article.tags = result["tags"]
    article.novelty_score = result["novelty_score"]
    article.commercial_potential = result["commercial_potential"]
    if result["summary"]:
        article.summary = result["summary"]

    embedding = await embed_text(result["summary"] or article.title)
    if embedding is not None:
        article.embedding = embedding

    article.is_classified = True
    await db.commit()
    await db.refresh(article)
    return article
