"""FastAPI application entry point.

Startup does three things (idempotent, safe to re-run):
    1. enable the pgvector extension
    2. create any missing tables from the SQLAlchemy models
    3. seed the sources table from thenewlayer_sources.txt if it is empty

TODO Phase 8: replace create_all with Alembic migrations before production.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import app_settings, articles, ideas, sources, stats, trends
from app.core.config import settings
from app.core.database import engine, get_session
from app.core.seed import seed_sources_if_empty
from app.models import Base

logger = logging.getLogger(__name__)

CORS_ORIGINS = [
    "http://localhost:3000",   # Next.js dev server
    "http://localhost",        # nginx
    "http://127.0.0.1:3000",
    "http://frontend:3000",    # in-network browsers (e.g. Playwright checks)
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)

    async with get_session() as session:
        added = await seed_sources_if_empty(session)
        if added:
            logger.info(f"Seeded {added} sources")

    yield

    await engine.dispose()


app = FastAPI(
    title="TheNewLayer API",
    description=(
        "Tech intelligence platform — scrapes 100+ sources, classifies "
        "content with AI agents, and generates startup ideas."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(articles.router)
app.include_router(sources.router)
app.include_router(trends.router)
app.include_router(ideas.router)
app.include_router(stats.router)
app.include_router(app_settings.router)


@app.get("/health", tags=["health"])
async def health():
    return {"status": "ok"}
