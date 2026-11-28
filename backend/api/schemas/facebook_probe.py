from __future__ import annotations

from pydantic import BaseModel, Field


class FacebookGroupProbeRequest(BaseModel):
    """
    Probe basic group read capabilities (harmless):
    - Read group object fields
    - Read group feed (1 item)

    This is meant to return the exact Graph error for debugging permissions / app review.
    """

    user_id: int = Field(..., description="Owner user id (MVP: no auth yet)")
    group_id: str = Field(..., description="Facebook Group id")

    # Use one of:
    page_internal_id: int | None = Field(
        default=None,
        description="If provided, uses the stored Page access token for this page connection (often insufficient for Groups).",
    )
    user_access_token: str | None = Field(
        default=None,
        description="If provided, uses this user access token (not stored). Usually required for groups read/post.",
    )

    include_post_test: bool = Field(
        default=False,
        description="If true, also tries a harmless POST to /{group_id}/feed (requires explicit confirm).",
    )
    confirm_post_test: bool = Field(
        default=False,
        description="Safety guard: must be true to actually attempt the post test.",
    )
    post_message: str | None = Field(
        default=None,
        description="Message to post when include_post_test=true and confirm_post_test=true.",
    )


class FacebookListGroupsRequest(BaseModel):
    user_access_token: str = Field(..., description="User access token (not stored).")
    limit: int = Field(default=25, description="Max groups to return (best-effort).")


class FacebookGroupInfo(BaseModel):
    id: str
    name: str | None = None
    privacy: str | None = None
    administrator: bool | None = None


class FacebookListGroupsResponse(BaseModel):
    ok: bool
    groups: list[FacebookGroupInfo] = Field(default_factory=list)
    error: FacebookProbeError | None = None


class FacebookGroupProbeBatchRequest(BaseModel):
    user_id: int = Field(..., description="Owner user id (MVP: no auth yet)")
    group_ids: list[str] = Field(..., description="Group IDs to probe")
    user_access_token: str = Field(..., description="User access token (not stored).")
    limit: int = Field(default=10, description="Max groups to probe from group_ids")


class FacebookGroupProbeBatchResponse(BaseModel):
    ok: bool
    results: list[FacebookGroupProbeResponse] = Field(default_factory=list)


class FacebookProbeError(BaseModel):
    http_status: int | None = None
    error_type: str | None = None
    error_code: int | None = None
    error_subcode: int | None = None
    message: str | None = None
    raw: dict | None = None


class FacebookGroupProbeResponse(BaseModel):
    ok: bool
    group_id: str
    token_source: str
    group_object: dict | None = None
    feed_sample: dict | None = None
    error: FacebookProbeError | None = None
