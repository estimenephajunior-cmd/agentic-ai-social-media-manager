from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.models.base import Base


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id"), index=True, nullable=False)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"), index=True, nullable=False)

    content: Mapped[str] = mapped_column(Text, nullable=False)
    media_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    media_urls: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    generation_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    request_key: Mapped[str | None] = mapped_column(String(192), unique=True, nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    publish_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_type: Mapped[str] = mapped_column(String(50), default="text", nullable=False)

    platform_post_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    post_status: Mapped[str] = mapped_column(String(50), default="draft", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    approved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    scheduled_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    engagement_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    engagement_points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    agent = relationship("Agent", back_populates="posts")
    comments = relationship("Comment", back_populates="post")
    analytics = relationship("Analytics", back_populates="post")
