from __future__ import annotations

from backend.content_engine.models import ContentResponse, ContentType, Platform, ViralPostSpec
from pydantic import BaseModel


class ContentGenerateRequest(BaseModel):
    agent_id: int
    platform: Platform = "facebook"
    content_type: ContentType = "text_post"
    spec: ViralPostSpec
    max_chars: int | None = 600


class ContentGenerateResponse(ContentResponse):
    pass

