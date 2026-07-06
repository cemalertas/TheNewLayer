"""articles table — every scraped article."""

import uuid
from datetime import datetime
from typing import Optional

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import settings
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Article(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "articles"

    # ── Core fields ────────────────────────────
    source_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    url: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    author: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    image_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    video_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Figure gallery (papers, illustrated articles) — filled on demand by
    # the fetch-content endpoint
    images: Mapped[Optional[list[str]]] = mapped_column(
        ARRAY(Text), nullable=True,
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    scraped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )

    # ── Classification fields ──────────────────
    domain: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True,
    )
    tags: Mapped[Optional[list[str]]] = mapped_column(
        ARRAY(String), nullable=True,
    )
    novelty_score: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True,
    )
    commercial_potential: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True,
    )
    is_classified: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True,
    )

    # ── Vector embedding ────────────────────────
    # Dimension comes from EMBEDDING_DIM (384 local MiniLM default,
    # 1536 for full-size OpenAI) — fixed at first DB init.
    embedding = mapped_column(Vector(settings.embedding_dim), nullable=True)

    # ── Relationships ──────────────────────────
    source = relationship("Source", back_populates="articles")

    def __repr__(self) -> str:
        return f"<Article {self.title[:60]!r}>"