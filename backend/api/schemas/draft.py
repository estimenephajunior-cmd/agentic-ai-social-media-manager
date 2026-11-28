from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class DraftGenerateRequest(BaseModel):
    agent_id: int
    topic: str
    content_type: str = Field(default="text_post", description="text_post|meme_post|quote_image|carousel_post|reel_script")
    variants: int = Field(default=3, ge=1, le=5)
    max_chars: int | None = 600


class DraftVariantResponse(BaseModel):
    id: int
    variant_index: int
    content: str
    media_url: str | None = None
    media_kind: str | None = None
    created_at: datetime


class DraftResponse(BaseModel):
    id: int
    agent_id: int
    page_id: int
    topic: str
    content_type: str
    status: str
    guardrails_report: dict
    created_at: datetime
    variants: list[DraftVariantResponse]


class DraftApproveRequest(BaseModel):
    variant_id: int
    scheduled_time: datetime | None = None
    publish_now: bool = False

