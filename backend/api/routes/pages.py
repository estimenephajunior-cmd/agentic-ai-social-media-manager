from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.page import (
    BulkConnectResponse,
    FacebookConnectFromUserTokenRequest,
    FacebookConnectGroupsFromUserTokenRequest,
    FacebookDiscoverRequest,
    FacebookDiscoverResponse,
    FacebookDiscoverGroupsResponse,
    FacebookDiscoveredPage,
    FacebookDiscoveredGroup,
    PageConnectRequest,
    PageResponse,
)
from backend.db.session import get_db
from backend.integrations.facebook.graph import list_managed_pages
from backend.models.page import Page
from backend.security.crypto import encrypt_token as _encrypt_token
from config.settings import settings

router = APIRouter()


def encrypt_token(value: str) -> str:
    try:
        return _encrypt_token(value)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(503, "Page token encryption is not configured correctly") from exc


def _graph_base() -> str:
    version = (getattr(settings, "facebook_graph_api_version", None) or "v23.0").strip()
    if not version.startswith("v"):
        version = f"v{version}"
    return f"https://graph.facebook.com/{version}"


@router.post("/connect", response_model=PageResponse)
def connect_page(payload: PageConnectRequest, db: Session = Depends(get_db)) -> PageResponse:
    page = Page(
        user_id=payload.user_id,
        platform=payload.platform,
        page_id=payload.page_id,
        access_token=encrypt_token(payload.access_token),
        page_name=payload.page_name,
    )
    db.add(page)
    db.commit()
    db.refresh(page)
    return PageResponse(
        id=page.id,
        user_id=page.user_id,
        platform=page.platform,
        page_id=page.page_id,
        page_name=page.page_name,
    )


@router.get("", response_model=list[PageResponse])
def list_pages(user_id: int, db: Session = Depends(get_db)) -> list[PageResponse]:
    pages = db.query(Page).filter(Page.user_id == user_id).all()
    return [
        PageResponse(
            id=p.id,
            user_id=p.user_id,
            platform=p.platform,
            page_id=p.page_id,
            page_name=p.page_name,
        )
        for p in pages
    ]


@router.post("/facebook/discover", response_model=FacebookDiscoverResponse)
def discover_facebook_pages(payload: FacebookDiscoverRequest) -> FacebookDiscoverResponse:
    """
    Discover managed Facebook Pages via Graph API using a user access token.

    This does NOT store the token; it only returns page ids/names for selection in the UI.
    """
    try:
        pages = list_managed_pages(user_access_token=payload.user_access_token)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    return FacebookDiscoverResponse(
        pages=[FacebookDiscoveredPage(page_id=p.page_id, page_name=p.name) for p in pages],
    )


@router.post("/facebook/discover-groups", response_model=FacebookDiscoverGroupsResponse)
def discover_facebook_groups(payload: FacebookDiscoverRequest) -> FacebookDiscoverGroupsResponse:
    """
    Discover Facebook Groups available to the user token.

    This does NOT store the token; it only returns group ids/names for selection in the UI.
    """
    import requests

    token = (payload.user_access_token or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="user_access_token is required")

    base = _graph_base()
    url = f"{base}/me/groups"
    resp = requests.get(
        url,
        params={"access_token": token, "fields": "id,name,privacy,administrator", "limit": 200},
        timeout=30,
    )
    try:
        j = resp.json()
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Facebook Graph non-JSON response: {resp.status_code} {resp.text[:2000]}")
    if resp.status_code >= 400:
        raise HTTPException(status_code=400, detail=str(j))

    groups: list[FacebookDiscoveredGroup] = []
    for item in (j.get("data") or []) if isinstance(j, dict) else []:
        if not isinstance(item, dict):
            continue
        gid = str(item.get("id") or "").strip()
        if not gid:
            continue
        groups.append(
            FacebookDiscoveredGroup(
                group_id=gid,
                group_name=item.get("name"),
                privacy=item.get("privacy"),
                administrator=bool(item.get("administrator")) if item.get("administrator") is not None else None,
            )
        )

    return FacebookDiscoverGroupsResponse(groups=groups)


@router.post("/facebook/connect-from-user-token", response_model=BulkConnectResponse)
def connect_facebook_pages_from_user_token(
    payload: FacebookConnectFromUserTokenRequest, db: Session = Depends(get_db)
) -> BulkConnectResponse:
    """
    Connect one or more Facebook Pages from a single user access token.

    Backend fetches Page access tokens via Graph API and stores them (encrypted).
    """
    try:
        discovered = list_managed_pages(user_access_token=payload.user_access_token)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    allowed: set[str] | None = None
    if payload.page_ids is not None:
        allowed = {pid.strip() for pid in payload.page_ids if pid and pid.strip()}

    out: list[PageResponse] = []
    for p in discovered:
        if allowed is not None and p.page_id not in allowed:
            continue
        if not p.page_access_token:
            continue

        existing = (
            db.query(Page)
            .filter(Page.user_id == payload.user_id, Page.platform == "facebook", Page.page_id == p.page_id)
            .one_or_none()
        )
        if existing:
            existing.access_token = encrypt_token(p.page_access_token)
            existing.page_name = p.name
            db.add(existing)
            db.flush()
            out.append(
                PageResponse(
                    id=existing.id,
                    user_id=existing.user_id,
                    platform=existing.platform,
                    page_id=existing.page_id,
                    page_name=existing.page_name,
                )
            )
            continue

        page = Page(
            user_id=payload.user_id,
            platform="facebook",
            page_id=p.page_id,
            access_token=encrypt_token(p.page_access_token),
            page_name=p.name,
        )
        db.add(page)
        db.flush()
        out.append(PageResponse(id=page.id, user_id=page.user_id, platform=page.platform, page_id=page.page_id, page_name=page.page_name))

    db.commit()
    return BulkConnectResponse(pages=out)


@router.post("/facebook/connect-groups-from-user-token", response_model=BulkConnectResponse)
def connect_facebook_groups_from_user_token(
    payload: FacebookConnectGroupsFromUserTokenRequest, db: Session = Depends(get_db)
) -> BulkConnectResponse:
    """
    Connect one or more Facebook Groups from a single user access token.

    Important:
    - Groups generally require a USER access token (not a Page token).
    - We store the provided user token (encrypted) against each connected group for future probing/automation.
    - This does NOT imply group posting/sharing is supported; use /facebook/probe/groups to verify permissions.
    """
    import requests

    token = (payload.user_access_token or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="user_access_token is required")

    base = _graph_base()
    url = f"{base}/me/groups"
    resp = requests.get(
        url,
        params={"access_token": token, "fields": "id,name,privacy,administrator", "limit": 200},
        timeout=30,
    )
    try:
        j = resp.json()
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Facebook Graph non-JSON response: {resp.status_code} {resp.text[:2000]}")
    if resp.status_code >= 400:
        raise HTTPException(status_code=400, detail=str(j))

    discovered = [x for x in (j.get("data") or []) if isinstance(x, dict)]

    allowed: set[str] | None = None
    if payload.group_ids is not None:
        allowed = {gid.strip() for gid in payload.group_ids if gid and gid.strip()}

    out: list[PageResponse] = []
    for g in discovered:
        gid = str(g.get("id") or "").strip()
        if not gid:
            continue
        if allowed is not None and gid not in allowed:
            continue

        existing = (
            db.query(Page)
            .filter(Page.user_id == payload.user_id, Page.platform == "facebook_group", Page.page_id == gid)
            .one_or_none()
        )
        if existing:
            existing.access_token = encrypt_token(token)
            existing.page_name = g.get("name")
            db.add(existing)
            db.flush()
            out.append(PageResponse(id=existing.id, user_id=existing.user_id, platform=existing.platform, page_id=existing.page_id, page_name=existing.page_name))
            continue

        row = Page(
            user_id=payload.user_id,
            platform="facebook_group",
            page_id=gid,
            access_token=encrypt_token(token),
            page_name=g.get("name"),
        )
        db.add(row)
        db.flush()
        out.append(PageResponse(id=row.id, user_id=row.user_id, platform=row.platform, page_id=row.page_id, page_name=row.page_name))

    db.commit()
    return BulkConnectResponse(pages=out)


@router.get("/{page_internal_id}", response_model=PageResponse)
def get_page(page_internal_id: int, db: Session = Depends(get_db)) -> PageResponse:
    page = db.get(Page, page_internal_id)
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")
    return PageResponse(
        id=page.id,
        user_id=page.user_id,
        platform=page.platform,
        page_id=page.page_id,
        page_name=page.page_name,
    )
