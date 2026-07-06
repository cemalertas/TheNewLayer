"""
Classifier agent — Phase 4, Agent 1 (spec.md §6).

For each new article:
    1. LLM call → domain, tags, novelty/commercial scores, summary
    2. embedding of the summary → articles.embedding (pgvector)
    3. is_classified = True

Degrades gracefully: without an LLM key the article is left unclassified
(the hourly classify_pending_articles backfill picks it up once a key is
configured).
"""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agents.prompts import CLASSIFIER_SYSTEM_PROMPT, DOMAINS
from app.core.celery_app import celery_app
from app.core.database import create_task_engine
from app.models import Article
from app.services.embedding import embed_text
from app.services.llm import complete_json, llm_available

logger = logging.getLogger(__name__)

CONTENT_TRUNCATE_CHARS = 2000
BACKFILL_BATCH_SIZE = 200
# Groq counts the max_tokens *reservation* against the TPM rate limit, so
# keep it just big enough for the JSON reply (~200 tokens in practice)
CLASSIFY_MAX_TOKENS = 600


def validate_classification(data: dict) -> dict:
    """Normalise/clamp raw LLM output into safe column values (pure)."""
    if not isinstance(data, dict):
        raise ValueError(f"classification is not an object: {type(data)}")

    domain = data.get("domain")
    if domain not in DOMAINS:
        domain = "General Tech"

    tags = data.get("tags") or []
    if not isinstance(tags, list):
        tags = []
    tags = [str(t).strip()[:80] for t in tags if str(t).strip()][:5]

    def clamp_score(value) -> int:
        try:
            return max(1, min(10, int(value)))
        except (TypeError, ValueError):
            return 1

    summary = str(data.get("summary") or "").strip() or None

    return {
        "domain": domain,
        "tags": tags,
        "novelty_score": clamp_score(data.get("novelty_score")),
        "commercial_potential": clamp_score(data.get("commercial_potential")),
        "summary": summary,
    }


@celery_app.task(
    name="app.agents.classifier_tasks.classify_article",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=30,
    retry_kwargs={"max_retries": 3},
    # Pace to fit Groq's free-tier 6k tokens/min (~1.2k tokens per call);
    # articles that still 429 out are caught by the hourly backfill
    rate_limit="4/m",
)
def classify_article(self, article_id: str) -> dict:
    return asyncio.run(_classify_article(article_id))


async def _classify_article(article_id: str) -> dict:
    if not llm_available():
        logger.info(
            f"classify_article({article_id}): no LLM key configured — skipping "
            "(backfill will retry once configured)"
        )
        return {"status": "no_llm", "article_id": article_id}

    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            article = await session.get(Article, article_id)
            if article is None:
                return {"status": "not_found", "article_id": article_id}
            if article.is_classified:
                return {"status": "already_classified", "article_id": article_id}

            body = (article.content or article.summary or "")[:CONTENT_TRUNCATE_CHARS]
            # fast=True → Groq's high-rate-limit model; classification is
            # the high-volume task, so this is what keeps it inside the
            # free tier
            raw = await complete_json(
                CLASSIFIER_SYSTEM_PROMPT,
                f"Title: {article.title}\n\nContent:\n{body}",
                max_tokens=CLASSIFY_MAX_TOKENS,
                fast=True,
            )
            result = validate_classification(raw)

            article.domain = result["domain"]
            article.tags = result["tags"]
            article.novelty_score = result["novelty_score"]
            article.commercial_potential = result["commercial_potential"]
            if result["summary"]:
                article.summary = result["summary"]

            # Embed the summary (falls back to title) for semantic search
            embedding = await embed_text(
                result["summary"] or article.title
            )
            if embedding is not None:
                article.embedding = embedding

            article.is_classified = True
            await session.commit()

            logger.info(
                f"classified {article_id}: {result['domain']} "
                f"novelty={result['novelty_score']} "
                f"embedded={embedding is not None}"
            )
            return {"status": "done", "article_id": article_id, **result}
    finally:
        await engine.dispose()


@celery_app.task(name="app.agents.classifier_tasks.classify_pending_articles")
def classify_pending_articles() -> dict:
    """Hourly backfill — queue classification for unclassified articles."""
    return asyncio.run(_classify_pending())


async def _classify_pending() -> dict:
    if not llm_available():
        logger.info("classify_pending_articles: no LLM key configured — skipping")
        return {"status": "no_llm", "queued": 0}

    engine = create_task_engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            result = await session.execute(
                select(Article.id)
                .where(Article.is_classified.is_(False))
                .order_by(Article.scraped_at.desc())
                .limit(BACKFILL_BATCH_SIZE)
            )
            ids = [row[0] for row in result.fetchall()]
    finally:
        await engine.dispose()

    for article_id in ids:
        classify_article.delay(str(article_id))

    logger.info(f"classify_pending_articles: queued {len(ids)}")
    return {"status": "done", "queued": len(ids)}
