from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class EngagementTaskCreateRequest(BaseModel):
    user_id: int = Field(..., description="Owner user id (MVP: no auth yet)")
    agent_id: int
    platform: str = "facebook"
    action_type: str = Field(..., description="like|comment|follow|share|group_post")
    target_url: str
    target_label: str | None = None
    scheduled_at: datetime | None = None


class EngagementTaskResponse(BaseModel):
    id: int
    user_id: int
    agent_id: int
    platform: str
    action_type: str
    target_url: str
    target_label: str | None = None
    status: str
    suggested_text: str | None = None
    approved_text: str | None = None
    scheduled_at: datetime | None = None
    approved_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class EngagementTaskApproveRequest(BaseModel):
    approved_text: str | None = None
    scheduled_at: datetime | None = None


class EngagementTaskCompleteRequest(BaseModel):
    status: str = Field("done", description="done|skipped")


class EngagementSuggestTextRequest(BaseModel):
    regenerate: bool = False


class EngagementBulkScheduleRequest(BaseModel):
    user_id: int = Field(..., description="Owner user id (MVP: no auth yet)")
    agent_id: int
    platform: str = "facebook"
    action_type: str = Field("follow", description="follow|like|comment|share|group_post")
    target_urls: list[str] = Field(..., description="List of target URLs to schedule")
    start_at: datetime | None = None
    interval_minutes: int = Field(60, ge=10, le=24 * 60, description="Spacing between actions")
