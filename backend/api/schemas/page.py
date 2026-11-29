from __future__ import annotations

from pydantic import BaseModel, Field


class PageConnectRequest(BaseModel):
    user_id: int = Field(..., description="Signed-in account ID")
    platform: str = Field("facebook", description="Platform name, e.g. facebook")
    page_id: str = Field(pattern=r'^\d{1,32}$')
    access_token: str = Field(min_length=1, max_length=8192)
    page_name: str | None = Field(default=None, max_length=255)


class PageResponse(BaseModel):
    id: int
    user_id: int
    platform: str
    page_id: str
    page_name: str | None = None


class FacebookDiscoverRequest(BaseModel):
    user_access_token: str = Field(min_length=1, max_length=8192, description="Facebook user access token (not stored)")


class FacebookDiscoveredPage(BaseModel):
    page_id: str
    page_name: str | None = None


class FacebookDiscoverResponse(BaseModel):
    pages: list[FacebookDiscoveredPage]


class FacebookDiscoveredGroup(BaseModel):
    group_id: str
    group_name: str | None = None
    privacy: str | None = None
    administrator: bool | None = None


class FacebookDiscoverGroupsResponse(BaseModel):
    groups: list[FacebookDiscoveredGroup]


class FacebookConnectFromUserTokenRequest(BaseModel):
    user_id: int = Field(..., description="Signed-in account ID")
    user_access_token: str = Field(min_length=1, max_length=8192, description="Facebook user access token (not stored)")
    page_ids: list[str] | None = Field(None, max_length=2000, description="If omitted, connect all discovered pages")


class FacebookConnectGroupsFromUserTokenRequest(BaseModel):
    user_id: int = Field(..., description="Owner user id (MVP: no auth yet)")
    user_access_token: str = Field(..., description="Facebook user access token (not stored)")
    group_ids: list[str] | None = Field(None, description="If omitted, connect all discovered groups")


class BulkConnectResponse(BaseModel):
    pages: list[PageResponse]
