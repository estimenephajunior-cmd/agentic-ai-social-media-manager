from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field
from typing import Literal


class CommentResponse(BaseModel):
    id: int
    post_id: int
    comment_id: str
    parent_comment_id: str | None = None
    author: str | None = None
    content: str
    sentiment: str | None = None
    reply_status: str
    like_count: int
    pinned: bool
    suggested_reply: str | None = None
    approved_reply: str | None = None
    platform_reply_id: str | None = None
    replied_at: datetime | None = None
    reply_error: str | None = None
    created_at: datetime


class SuggestReplyResponse(BaseModel):
    comment_id: int
    suggested_reply: str


class ApproveReplyRequest(BaseModel):
    reply: str | None = None
    replace: bool = False


class SuggestRepliesBatchRequest(BaseModel):
    comment_ids: list[int]
    regenerate: bool = False


class SuggestRepliesBatchResponse(BaseModel):
    results: list[SuggestReplyResponse]


class ReplyReconcileRequest(BaseModel):
    checked_on_facebook: Literal[True]
    outcome: Literal['replied', 'not_replied']
    platform_reply_id: str | None = Field(default=None, min_length=1, max_length=128)
