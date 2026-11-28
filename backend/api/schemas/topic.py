from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class TopicSourceCreateRequest(BaseModel):
    agent_id: int
    kind: str = Field(..., description="seed|rss")
    config: dict = Field(default_factory=dict)
    enabled: bool = True


class TopicSourceResponse(BaseModel):
    id: int
    agent_id: int
    kind: str
    config: dict
    enabled: bool
    created_at: datetime


class TopicCreateRequest(BaseModel):
    agent_id: int
    title: str
    url: str | None = None


class SeedTopicsRequest(BaseModel):
    agent_id: int
    topics: list[str] = Field(default_factory=list)


class TopicResponse(BaseModel):
    id: int
    agent_id: int
    source_id: int | None = None
    title: str
    url: str | None = None
    status: str
    published_at: datetime | None = None
    created_at: datetime


class BulkDeleteTopicsRequest(BaseModel):
    agent_id: int
    topic_ids: list[int] = Field(default_factory=list)


class DiscoverRssRequest(BaseModel):
    url: str


class DiscoverRssCandidate(BaseModel):
    url: str
    entries: int = 0
    title: str | None = None


class DiscoverRssResponse(BaseModel):
    input_url: str
    best_url: str | None = None
    candidates: list[DiscoverRssCandidate] = Field(default_factory=list)
