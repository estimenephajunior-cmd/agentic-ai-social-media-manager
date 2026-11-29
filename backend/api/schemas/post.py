from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator, field_serializer


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class PostCreateRequest(BaseModel):
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)
    agent_id: int
    page_id: int
    content: str = Field(max_length=63206)
    media_url: str | None = None
    media_urls: list[str] = Field(default_factory=list, max_length=10)
    content_type: str | None = None
    scheduled_time: datetime | None = None
    publish_now: bool = Field(default=False, description="If true, enqueue immediate publish via workers")
    approved: bool = Field(default=False, description="If true, this post is approved for publishing when due")

    _to_utc = field_validator('scheduled_time')(as_utc)


class PostResponse(BaseModel):
    revision: int = 1
    id: int
    agent_id: int
    page_id: int
    content: str
    media_url: str | None = None
    media_urls: list[str] = Field(default_factory=list)
    content_type: str
    post_status: str
    error_message: str | None = None
    approved: bool = False
    approved_at: datetime | None = None
    scheduled_time: datetime | None = None
    published_time: datetime | None = None

    @field_serializer('approved_at', 'scheduled_time', 'published_time', when_used='json')
    def serialize_timestamp(self, value: datetime | None):
        value = as_utc(value)
        return value.isoformat() if value else None


class PostUpdateRequest(BaseModel):
    expected_revision: int | None = Field(default=None, ge=1)
    content: str | None = Field(default=None, max_length=63206)
    media_url: str | None = None
    media_urls: list[str] | None = Field(default=None, max_length=10)
    content_type: str | None = None
    scheduled_time: datetime | None = None
    post_status: str | None = None
    approved: bool | None = None

    _to_utc = field_validator('scheduled_time')(as_utc)


class PostReconcileRequest(BaseModel):
    outcome: Literal["published", "not_published"]
    checked_on_facebook: Literal[True]
    platform_post_id: str | None = Field(default=None, min_length=1, max_length=128)
    published_time: datetime | None = None

    _to_utc = field_validator('published_time')(as_utc)
