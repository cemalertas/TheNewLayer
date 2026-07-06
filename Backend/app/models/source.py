"""sources table — each row is one website/feed to scrape."""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Source(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "sources"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    feed_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True,
    )  # AI/ML, Software Engineering, Embedded Systems, CS Theory, General Tech

    scrape_method: Mapped[str] = mapped_column(
        String(20), nullable=False, default="rss",
    )  # rss | html | playwright

    article_selector: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
    )  # CSS selector for html/playwright methods

    content_selector: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
    )  # optional CSS selector for the article body on detail pages

    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False,
    )
    last_scraped_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    scrape_interval_hours: Mapped[int] = mapped_column(
        Integer, default=6, nullable=False,
    )

    # ── Relationships ──────────────────────────
    articles = relationship("Article", back_populates="source", lazy="selectin")
    scrape_jobs = relationship("ScrapeJob", back_populates="source", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Source {self.name!r} [{self.scrape_method}]>"