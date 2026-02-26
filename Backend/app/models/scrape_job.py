import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ScrapeJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "scrape_jobs"

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False, index=True,
    )  # pending | running | done | failed

    articles_found: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False,
    )
    articles_new: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False,
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
    )

    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    # ── Relationships ──────────────────────────
    source = relationship("Source", back_populates="scrape_jobs")

    def __repr__(self) -> str:
        return f"<ScrapeJob {self.id} [{self.status}]>"