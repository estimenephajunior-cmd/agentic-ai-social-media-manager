from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict


ContentType = Literal["meme", "educational", "news", "community", "text", "story"]


class AgentContext(TypedDict):
    agent_id: int
    page_internal_id: int
    platform: str
    platform_page_id: str
    name: str
    description: str
    personality: str
    tone: str
    writing_style: str
    posting_frequency: int
    content_mix: dict[str, Any]
    hashtags_strategy: str
    engagement_style: str


class AgentCycleState(TypedDict, total=False):
    agent_id: int

    now_iso: str

    context: AgentContext
    selected_content_type: ContentType
    drafted_content: str
    drafted_media_url: str | None
    drafted_image_prompt: str | None

    post_db_id: int
    platform_post_id: str | None

    published: bool

    monitored_posts: list[dict[str, Any]]
    replied_comments: int

    insights: dict[str, Any]
    generation: dict[str, Any]
    dispatch: dict[str, Any]
    adjustments: dict[str, Any]

    errors: list[str]
