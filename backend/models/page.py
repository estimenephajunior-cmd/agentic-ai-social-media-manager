from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.models.base import Base


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)

    platform: Mapped[str] = mapped_column(String(50), nullable=False)  # e.g. "facebook"
    page_id: Mapped[str] = mapped_column(String(128), nullable=False)  # platform page id
    access_token: Mapped[str] = mapped_column(Text, nullable=False)  # Fernet ciphertext
    page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    credential_issue_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    agents = relationship("Agent", back_populates="page")

