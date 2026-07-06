"""Pydantic response/request schemas for the REST API."""

from datetime import datetime
from typing import Generic, Optional, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    """Standard pagination envelope for every list endpoint."""
    items: list[T]
    total: int
    page: int
    page_size: int
    has_next: bool


# ── Articles ───────────────────────────────────────────────────────

class ArticleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: Optional[UUID]
    url: str
    title: str
    summary: Optional[str]
    author: Optional[str]
    image_url: Optional[str]
    video_url: Optional[str]
    published_at: Optional[datetime]
    scraped_at: datetime
    domain: Optional[str]
    tags: Optional[list[str]]
    novelty_score: Optional[int]
    commercial_potential: Optional[int]
    is_classified: bool


class ArticleDetailOut(ArticleOut):
    content: Optional[str]
    images: Optional[list[str]]


# ── Sources ────────────────────────────────────────────────────────

class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    url: str
    feed_url: Optional[str]
    category: str
    scrape_method: str
    is_active: bool
    last_scraped_at: Optional[datetime]
    scrape_interval_hours: int


class ScrapeQueuedOut(BaseModel):
    queued: bool
    source_id: UUID
    task_id: str


# ── Trends ─────────────────────────────────────────────────────────

class TrendOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: Optional[str]
    domain: Optional[str]
    article_ids: Optional[list[UUID]]
    heat_score: float
    detected_at: datetime
    expires_at: Optional[datetime]


# ── Startup ideas ──────────────────────────────────────────────────

class IdeaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: str
    problem_solved: Optional[str]
    tech_stack: Optional[list[str]]
    market_size: Optional[str]
    difficulty: Optional[str]
    time_to_mvp: Optional[str]
    revenue_model: Optional[str]
    estimated_cost_to_start: Optional[str]
    source_article_ids: Optional[list[UUID]]
    trend_id: Optional[UUID]
    upvotes: int
    is_featured: bool
    created_at: datetime


class IdeaGenerateIn(BaseModel):
    topic: str = Field(min_length=3, max_length=200)
    constraints: Optional[str] = Field(default=None, max_length=500)

    model_config = ConfigDict(str_strip_whitespace=True)


class IdeaFromArticlesIn(BaseModel):
    article_ids: list[UUID] = Field(min_length=2, max_length=12)


class IdeaDraftOut(BaseModel):
    """A generated-but-not-saved idea candidate (combine page review)."""
    title: str
    description: str
    problem_solved: Optional[str] = None
    tech_stack: Optional[list[str]] = None
    market_size: Optional[str] = None
    difficulty: Optional[str] = None
    time_to_mvp: Optional[str] = None
    revenue_model: Optional[str] = None
    estimated_cost_to_start: Optional[str] = None
    source_article_ids: Optional[list[UUID]] = None


class IdeaCreateIn(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(min_length=10)
    problem_solved: Optional[str] = None
    tech_stack: Optional[list[str]] = None
    market_size: Optional[str] = Field(default=None, max_length=100)
    difficulty: Optional[str] = Field(default=None, pattern="^(Low|Medium|High)$")
    time_to_mvp: Optional[str] = Field(default=None, max_length=50)
    revenue_model: Optional[str] = None
    estimated_cost_to_start: Optional[str] = Field(default=None, max_length=100)
    source_article_ids: Optional[list[UUID]] = None

    model_config = ConfigDict(str_strip_whitespace=True)


# ── Stats ──────────────────────────────────────────────────────────

class StatsOut(BaseModel):
    articles_total: int
    articles_today: int
    articles_unclassified: int
    sources_total: int
    sources_active: int
    trends_total: int
    ideas_total: int
