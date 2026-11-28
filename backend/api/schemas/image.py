from __future__ import annotations

from pydantic import BaseModel, Field


class ImageGenerateRequest(BaseModel):
    prompt: str
    size: str = Field(default="1024x1024", description="OpenAI size string like 1024x1024")


class ImageGenerateResponse(BaseModel):
    provider: str
    model: str
    prompt: str
    b64_png: str | None = None
    url: str | None = None

