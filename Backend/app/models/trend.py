"""trends table — detected emerging topics."""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Trend(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "trends"

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    domain: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True,
    )

    # Store article IDs that belong to this trend cluster
    article_ids: Mapped[Optional[list]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=True,
    )

    heat_score: Mapped[float] = mapped_column(
        Float, default=0.0, nullable=False, index=True,
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    # ── Relationships ──────────────────────────
    ideas = relationship("StartupIdea", back_populates="trend", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Trend {self.title!r} heat={self.heat_score}>"