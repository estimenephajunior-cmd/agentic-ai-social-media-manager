from __future__ import annotations

from pydantic import BaseModel, Field


class BrowserCaptureRequest(BaseModel):
    agent_id: int = Field(..., description="Agent requesting the capture (used for storage scoping)")
    url: str
    full_page: bool = True
    wait_ms: int = Field(default=1200, ge=0, le=5000)
    viewport_width: int = Field(default=1280, ge=320, le=2560)
    viewport_height: int = Field(default=720, ge=240, le=2560)


class BrowserCaptureResponse(BaseModel):
    agent_id: int
    url: str
    media_url: str
    rel_path: str

