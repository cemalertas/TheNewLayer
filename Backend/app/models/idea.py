"""startup_ideas table — AI-generated startup concepts."""

import uuid
from typing import Optional

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class StartupIdea(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "startup_ideas"

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    problem_solved: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    tech_stack: Mapped[Optional[list[str]]] = mapped_column(
        ARRAY(String), nullable=True,
    )
    market_size: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
    )

    difficulty: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True,
    )  # Low | Medium | High

    time_to_mvp: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
    )  # e.g. "6–8 weeks"

    revenue_model: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
    )
    estimated_cost_to_start: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
    )

    source_article_ids: Mapped[Optional[list]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=True,
    )

    trend_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trends.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    upvotes: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False,
    )
    is_featured: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True,
    )

    # ── Relationships ──────────────────────────
    trend = relationship("Trend", back_populates="ideas")

    def __repr__(self) -> str:
        return f"<StartupIdea {self.title!r}>"