from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.page import (
    BulkConnectResponse,
    FacebookConnectFromUserTokenRequest,
    FacebookDiscoverRequest,
    FacebookDiscoverResponse,
    FacebookDiscoveredPage,
    PageConnectRequest,
    PageResponse,
)
from backend.db.session import get_db
from backend.integrations.facebook.graph import list_managed_pages
from backend.models.page import Page
from backend.models.operations import SecurityEvent
from backend.security.crypto import encrypt_token as _encrypt_token

router = APIRouter()


def encrypt_token(value: str) -> str:
    try:
        return _encrypt_token(value)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(503, "Page token encryption is not configured correctly") from exc


def _lock_connections(db: Session, user_id: int) -> None:
    from backend.models.user import User
    if db.info.get("tenant_id") != user_id:
        raise HTTPException(403, "Page owner must match the signed-in account")
    db.query(User).filter(User.id == user_id).update({User.id: User.id}, synchronize_session=False)


def _store_connection(db: Session, user_id: int, page_id: str, token: str, name: str | None) -> Page:
    page = db.query(Page).filter_by(user_id=user_id, platform="facebook", page_id=page_id).one_or_none()
    encrypted = encrypt_token(token)
    if page is None:
        page = Page(user_id=user_id, platform="facebook", page_id=page_id, access_token=encrypted, page_name=name)
        db.add(page)
    else:
        page.access_token = encrypted
        page.credential_issue_at = None
        if name is not None:
            page.page_name = name
    db.add(SecurityEvent(user_id=user_id, event_type='page_credentials_updated'))
    db.flush()
    return page


def _page_data(page: Page) -> PageResponse:
    return PageResponse(id=page.id, user_id=page.user_id, platform=page.platform, page_id=page.page_id, page_name=page.page_name)


@router.post("/connect", response_model=PageResponse)
def connect_page(payload: PageConnectRequest, db: Session = Depends(get_db)) -> PageResponse:
    if payload.platform != "facebook":
        raise HTTPException(422, "Connect a Facebook Page")
    _lock_connections(db, payload.user_id)
    page = _store_connection(db, payload.user_id, payload.page_id, payload.access_token, payload.page_name)
    result = _page_data(page)
    db.commit()
    return result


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
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from None

    return FacebookDiscoverResponse(
        pages=[FacebookDiscoveredPage(page_id=p.page_id, page_name=p.name) for p in pages],
    )


@router.post("/facebook/discover-groups", status_code=410)
def discover_facebook_groups():
    raise HTTPException(410, "Meta retired the Groups API. Connect a Facebook Page instead.")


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
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from None

    _lock_connections(db, payload.user_id)
    selected = {page_id.strip() for page_id in payload.page_ids} if payload.page_ids is not None else None
    pages = [
        _page_data(_store_connection(db, payload.user_id, page.page_id, page.page_access_token, page.name))
        for page in discovered
        if page.page_access_token and (selected is None or page.page_id in selected)
    ]
    db.commit()
    return BulkConnectResponse(pages=pages)


@router.post("/facebook/connect-groups-from-user-token", status_code=410)
def connect_facebook_groups_from_user_token():
    raise HTTPException(410, "Meta retired the Groups API. Connect a Facebook Page instead.")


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
