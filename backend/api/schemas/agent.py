from __future__ import annotations

import math
from datetime import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, Field, model_validator


class _AgentInput(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def validate_configuration(cls, values):
        if not isinstance(values, dict):
            return values
        if any(value is None for value in values.values()):
            raise ValueError("Agent fields cannot be null; omit unchanged fields")
        limits = {"posting_frequency": (1, 48), "hashtags_per_post": (0, 30),
                  "max_replies_per_hour": (0, 300), "max_likes_per_hour": (0, 1000),
                  "pin_min_like_count": (0, 1000000), "pin_top_n": (1, 1),
                  "story_delay_seconds": (0, 300), "recent_headlines_days": (1, 30)}
        for field, (low, high) in limits.items():
            if field in values:
                try:
                    v = float(values[field])
                except (TypeError, ValueError):
                    raise ValueError(f"{field} must be an integer")
                if not math.isfinite(v) or not v.is_integer() or not low <= v <= high:
                    raise ValueError(f"{field} must be between {low} and {high}")
        if "name" in values and (not str(values["name"]).strip() or len(str(values["name"])) > 255):
            raise ValueError("Agent name must contain 1 to 255 characters")
        if "status" in values and values["status"] not in {"active", "paused", "inactive"}:
            raise ValueError("status must be active, paused, or inactive")
        if "story_template" in values and values["story_template"] not in {"twitter_light", "twitter_dark", "text_only"}:
            raise ValueError("Invalid story template")
        for field in ("content_mix", "content_types", "template_mix", "quote_template_mix"):
            mix = values.get(field)
            if mix is None:
                continue
            if not isinstance(mix, dict) or len(mix) > 50:
                raise ValueError(f"{field} must be a weight mapping with at most 50 entries")
            for weight in mix.values():
                if not isinstance(weight, (int, float)) or not math.isfinite(weight) or not 0 <= weight <= 100000:
                    raise ValueError(f"{field} weights must be finite nonnegative numbers")
        schedule = values.get("posting_schedule", {})
        if not isinstance(schedule, dict):
            raise ValueError("posting_schedule must be an object")
        if schedule:
            if schedule.get("type", "frequency") not in {"custom", "frequency"}:
                raise ValueError("Invalid schedule type")
            try:
                ZoneInfo(str(schedule.get("timezone", "UTC")))
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("Invalid schedule timezone")
            if schedule.get("type") == "custom":
                times = schedule.get("times")
                if not isinstance(times, list) or not 1 <= len(times) <= 48:
                    raise ValueError("Custom schedules need 1 to 48 times")
                for raw in times:
                    try:
                        if not isinstance(raw, str) or len(raw) != 5 or raw[2] != ":":
                            raise ValueError()
                        time(hour=int(raw[:2]), minute=int(raw[3:]))
                    except (ValueError, TypeError):
                        raise ValueError("Schedule times must use HH:MM")
                if len(set(times)) != len(times):
                    raise ValueError("Schedule times must be unique")
            elif "posts_per_day" in schedule:
                n = schedule["posts_per_day"]
                if not isinstance(n, int) or not 1 <= n <= 48:
                    raise ValueError("posts_per_day must be between 1 and 48")
        guardrails = values.get("guardrails", {})
        if not isinstance(guardrails, dict):
            raise ValueError("guardrails must be an object")
        if "preview_mode" in guardrails and not isinstance(guardrails["preview_mode"], bool):
            raise ValueError("preview_mode must be a boolean")
        return values


class AgentCreateRequest(_AgentInput):
    user_id: int = Field(..., description="Owner user id (MVP: no auth yet)")
    page_id: int = Field(..., description="Internal Pages.id")

    name: str
    description: str = ""
    personality: str = ""
    tone: str = ""
    writing_style: str = ""
    instructions: str = ""
    posting_frequency: int = 1
    content_mix: dict = Field(default_factory=dict)
    posting_schedule: dict = Field(default_factory=dict)
    hashtags_strategy: str = ""
    permanent_hashtags: list[str] = Field(default_factory=list, description="Hashtags appended to every post")
    hashtag_bank: list[str] = Field(default_factory=list, description="Hashtag group/bank to sample from per post")
    hashtags_per_post: int = Field(default=4, description="How many non-permanent hashtags to include per post")
    engagement_style: str = ""
    auto_reply_enabled: bool = True
    max_replies_per_hour: int = 15

    autolike_enabled: bool = True
    like_comments_enabled: bool = True
    max_likes_per_hour: int = 60

    pin_enabled: bool = False
    pin_min_like_count: int = 3
    pin_top_n: int = 1
    guardrails: dict = Field(default_factory=dict)
    template_mix: dict = Field(default_factory=dict, description="Weighted template mix for text posts")
    quote_template_mix: dict = Field(default_factory=dict, description="Weighted template mix for quote images")
    story_enabled: bool = Field(default=False, description="If true, this agent can publish Facebook Page Stories (photo stories).")
    story_share_all_posts: bool = Field(default=False, description="If true, every published feed post will also be cross-posted to Stories.")
    story_delay_seconds: int = Field(default=20, description="Delay between feed publish and story publish (best-effort).")
    story_template: str = Field(default="twitter_dark", description="Render template used to create a story snapshot when needed (twitter_light|twitter_dark|text_only).")
    recent_headlines_days: int = Field(default=10, description="How many days of recently-used headline cache to keep (7-14 recommended).")
    # Backward compatibility (older clients may send this)
    content_types: dict = Field(default_factory=dict)
    status: str = "paused"


class AgentResponse(BaseModel):
    id: int
    user_id: int
    page_id: int
    name: str
    description: str
    personality: str
    tone: str
    writing_style: str
    instructions: str
    posting_frequency: int
    content_mix: dict
    posting_schedule: dict
    hashtags_strategy: str
    permanent_hashtags: list[str]
    hashtag_bank: list[str]
    hashtags_per_post: int
    engagement_style: str
    auto_reply_enabled: bool
    max_replies_per_hour: int
    autolike_enabled: bool
    like_comments_enabled: bool
    max_likes_per_hour: int
    pin_enabled: bool
    pin_min_like_count: int
    pin_top_n: int
    guardrails: dict
    template_mix: dict
    quote_template_mix: dict
    story_enabled: bool
    story_share_all_posts: bool
    story_delay_seconds: int
    story_template: str
    recent_headlines_days: int
    content_types: dict
    status: str


class AgentUpdateRequest(_AgentInput):
    name: str | None = None
    description: str | None = None
    personality: str | None = None
    tone: str | None = None
    writing_style: str | None = None
    instructions: str | None = None
    posting_frequency: int | None = None
    content_mix: dict | None = None
    posting_schedule: dict | None = None
    hashtags_strategy: str | None = None
    permanent_hashtags: list[str] | None = None
    hashtag_bank: list[str] | None = None
    hashtags_per_post: int | None = None
    engagement_style: str | None = None
    auto_reply_enabled: bool | None = None
    max_replies_per_hour: int | None = None
    autolike_enabled: bool | None = None
    like_comments_enabled: bool | None = None
    max_likes_per_hour: int | None = None
    pin_enabled: bool | None = None
    pin_min_like_count: int | None = None
    pin_top_n: int | None = None
    guardrails: dict | None = None
    template_mix: dict | None = None
    quote_template_mix: dict | None = None
    story_enabled: bool | None = None
    story_share_all_posts: bool | None = None
    story_delay_seconds: int | None = None
    story_template: str | None = None
    recent_headlines_days: int | None = None
    # Backward compatibility (older clients may still patch this)
    content_types: dict | None = None
    status: str | None = None
