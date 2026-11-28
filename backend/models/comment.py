from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.models.base import Base


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"), index=True, nullable=False)

    comment_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)  # platform comment id
    # If this is a reply to another comment, store the parent platform comment id.
    parent_comment_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    sentiment: Mapped[str | None] = mapped_column(String(50), nullable=True)
    reply_status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    like_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pinned: Mapped[bool] = mapped_column(default=False, nullable=False)
    suggested_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When we publish a reply, store the platform id of the reply comment so we can delete/repost later.
    platform_reply_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reply_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reply_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    post = relationship("Post", back_populates="comments")
