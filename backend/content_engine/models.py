from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


Platform = Literal["facebook"]
ContentType = Literal[
    "text_post",
    "image_post",
    "meme_post",
    "quote_image",
    "carousel_post",
    "story_image",
    "reel_script",
    "hashtags",
    "caption",
    "comment_reply",
    "outreach_comment",
]


class ViralPostSpec(BaseModel):
    """
    The spec you provided (hook + insight + CTA) generalized into a reusable schema.
    """

    topic: str
    tone: list[str] = Field(default_factory=lambda: ["funny", "engaging", "short"])
    include_hook: bool = True
    include_insight: bool = True
    include_call_to_action: bool = True
    include_question: bool = True


class ContentRequest(BaseModel):
    agent_id: int
    platform: Platform = "facebook"
    content_type: ContentType = "text_post"
    spec: ViralPostSpec

    # Optional: constrain output
    max_chars: int | None = 600


class TextPost(BaseModel):
    hook: str
    insight: str
    call_to_action: str
    body: str
    hashtags: list[str] = Field(default_factory=list)


class Caption(BaseModel):
    caption: str
    hashtags: list[str] = Field(default_factory=list)


class MemePost(BaseModel):
    top_text: str
    bottom_text: str
    image_prompt: str
    caption: str
    hashtags: list[str] = Field(default_factory=list)


class QuoteImage(BaseModel):
    quote: str
    attribution: str | None = None
    image_prompt: str
    caption: str
    hashtags: list[str] = Field(default_factory=list)


class CarouselPost(BaseModel):
    title: str
    slides: list[str]
    cover_image_prompt: str | None = None
    slide_image_prompts: list[str] = Field(default_factory=list)
    caption: str
    hashtags: list[str] = Field(default_factory=list)


class ReelScript(BaseModel):
    hook: str
    beats: list[str]
    call_to_action: str
    on_screen_text: list[str] = Field(default_factory=list)
    caption: str
    hashtags: list[str] = Field(default_factory=list)


class ContentResponse(BaseModel):
    agent_id: int
    platform: Platform
    content_type: ContentType
    topic: str
    provider: str
    output: dict[str, Any]
