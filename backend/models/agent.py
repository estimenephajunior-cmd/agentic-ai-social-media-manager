from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.models.base import Base


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"), index=True, nullable=False)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    personality: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    tone: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    writing_style: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    # Long-form instruction "playbook" that the agent must follow when writing posts/captions/replies.
    instructions: Mapped[str] = mapped_column(Text, default="", nullable=False)

    posting_frequency: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # posts per day
    # Prefer content_mix going forward; content_types is kept for backward compatibility.
    content_mix: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    content_types: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Scheduler configuration (Module 5)
    # Example:
    # {"type":"frequency","posts_per_day":3,"timezone":"America/New_York"}
    # {"type":"custom","times":["09:00","13:00","17:00"],"timezone":"America/New_York"}
    posting_schedule: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    hashtags_strategy: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    # Hashtag controls (Module 3 - Content Generation)
    # - permanent_hashtags: always appended to every post
    # - hashtag_bank: "group" of hashtags the agent can sample from per post
    # - hashtags_per_post: how many non-permanent hashtags to include (best-effort)
    permanent_hashtags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    hashtag_bank: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    hashtags_per_post: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    engagement_style: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    auto_reply_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    max_replies_per_hour: Mapped[int] = mapped_column(Integer, default=15, nullable=False)

    autolike_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    like_comments_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    max_likes_per_hour: Mapped[int] = mapped_column(Integer, default=60, nullable=False)

    pin_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    pin_min_like_count: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    pin_top_n: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # Guardrails per agent (forbidden words/topics, allowlists, preview mode, etc.)
    guardrails: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Template selection mix (for text posts). Example:
    # {"text_only": 0.6, "twitter_light": 0.3, "twitter_dark": 0.1}
    template_mix: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Quote/quote-card template selection mix (for quote_image renderer).
    # Keys are template ids (e.g. quote_1_black_serif_big) with numeric weights.
    quote_template_mix: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Stories (Facebook Page Stories)
    story_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    # If true, every feed post published by this agent will also be cross-posted as a story.
    story_share_all_posts: Mapped[bool] = mapped_column(default=False, nullable=False)
    # Delay between feed post publish and story publish (best-effort).
    story_delay_seconds: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    # Render template for story snapshot when we need to generate one (twitter_light/twitter_dark/text_only).
    story_template: Mapped[str] = mapped_column(String(50), default="twitter_dark", nullable=False)

    # Recently used headlines cache (for multi-feed/topic linking)
    # Stored as a small list of objects:
    # [{"topic_id": 123, "title": "...", "url": "...", "used_at": "2026-03-17T12:34:56Z"}]
    recent_headlines: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # How many days of cache to keep. Recommended: 7-14.
    recent_headlines_days: Mapped[int] = mapped_column(Integer, default=10, nullable=False)

    status: Mapped[str] = mapped_column(String(50), default="active", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    page = relationship("Page", back_populates="agents")
    posts = relationship("Post", back_populates="agent")
