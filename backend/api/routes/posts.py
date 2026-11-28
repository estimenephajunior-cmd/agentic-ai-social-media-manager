from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import inspect

from backend.api.schemas.post import PostCreateRequest, PostResponse, PostUpdateRequest, PostReconcileRequest
from sqlalchemy.exc import IntegrityError
from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.page import Page
from backend.models.post import Post
from backend.publishing import dispatch_post
from backend.security.guardrails import validate_post
from datetime import datetime, timezone
import hashlib
import json

router = APIRouter()


def post_response(post: Post) -> PostResponse:
    return PostResponse(**{field: getattr(post, field) for field in PostResponse.model_fields})


@router.get("/{post_id}", response_model=PostResponse)
def get_post(post_id: int, db: Session = Depends(get_db)) -> PostResponse:
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(404, "Post not found")
    return post_response(post)


@router.post("/{post_id}/reconcile")
def reconcile_post(post_id: int, payload: PostReconcileRequest, db: Session = Depends(get_db)) -> dict:
    """Record the owner's Facebook check without risking an automatic resend."""
    post = db.query(Post).filter(Post.id == post_id).with_for_update().first()
    if not post:
        raise HTTPException(404, "Post not found")
    if post.post_status != "uncertain":
        raise HTTPException(409, "Only uncertain sends can be reconciled")
    if payload.outcome == "published":
        if not (payload.platform_post_id or "").strip():
            raise HTTPException(400, "Provide the post ID found on Facebook")
        post.platform_post_id = payload.platform_post_id.strip()
        post.post_status = "published"
        post.published_time = payload.published_time or datetime.now(timezone.utc)
    else:
        if payload.platform_post_id:
            raise HTTPException(400, "Do not supply a Facebook post ID for an unpublished post")
        post.post_status = "draft"
        post.scheduled_time = None
        post.approved = False
        post.approved_at = None
    post.error_message = None
    post.publish_started_at = None
    try:
        _commit_edit(db, post, "uncertain")
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That Facebook post is already linked to another record") from None
    return {"ok": True, "post_status": post.post_status}


def _validate_content(post: Post, db: Session) -> None:
    agent = db.get(Agent, post.agent_id)
    issues = validate_post(text=post.content, guardrails=agent.guardrails or {})
    if not post.content.strip() or issues:
        raise HTTPException(status_code=400, detail={"guardrails_blocked": issues or ["empty_content"]})
    _validate_media(post, db)


def _validate_media(post: Post, db: Session) -> None:
    from backend.security.media import private_key, check_media_owner
    agent = db.get(Agent, post.agent_id)
    for url in ([post.media_url] if post.media_url else []) + list(post.media_urls or []):
        key = private_key(url)
        if key:
            check_media_owner(db, key, agent.user_id)
        elif not url.startswith('https://'):
            raise HTTPException(400, 'Media must use private storage or an HTTPS URL')



def _commit_edit(db: Session, post: Post, old_status: str) -> None:
    values = {attr.key: getattr(post, attr.key) for attr in inspect(post).attrs if attr.history.has_changes()}
    post_id = post.id
    revision = post.revision
    # Discard the ORM's pending writes, then apply them only while the row is
    # still in the editable state observed by this request. This covers SQLite
    # as well as Postgres and cannot overwrite a worker's publishing claim.
    db.expire(post)
    if values:
        values["revision"] = revision + 1
        changed = db.query(Post).filter(Post.id == post_id, Post.post_status == old_status, Post.revision == revision, Post.platform_post_id.is_(None)).update(values, synchronize_session=False)
        if not changed:
            db.rollback()
            raise HTTPException(status_code=409, detail="Post changed while editing; refresh before retrying")
    db.commit()
    db.refresh(post)


@router.post("", response_model=PostResponse)
def create_post(payload: PostCreateRequest, db: Session = Depends(get_db)) -> PostResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Invalid agent_id")

    page = db.get(Page, payload.page_id)
    if not page:
        raise HTTPException(status_code=400, detail="Invalid page_id")

    if agent.page_id != page.id:
        raise HTTPException(status_code=400, detail="Agent is not connected to this page")

    fingerprint = hashlib.sha256(json.dumps(payload.model_dump(mode="json", exclude={"idempotency_key"}), sort_keys=True).encode()).hexdigest()
    request_key = f"{agent.user_id}:{payload.idempotency_key}" if payload.idempotency_key else None
    if request_key:
        existing = db.query(Post).filter(Post.request_key == request_key).first()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise HTTPException(409, "Idempotency key was already used for different content")
            return post_response(existing)

    post = Post(
        agent_id=payload.agent_id,
        page_id=payload.page_id,
        content=payload.content,
        request_key=request_key,
        request_fingerprint=fingerprint if request_key else None,
        media_url=payload.media_url,
        media_urls=payload.media_urls,
        content_type=payload.content_type or ("image" if payload.media_url else "text"),
        scheduled_time=None if payload.publish_now else payload.scheduled_time,
        post_status="queued" if payload.publish_now else ("scheduled" if payload.scheduled_time else "draft"),
        approved=bool(payload.approved or payload.publish_now),
        approved_at=(datetime.now(timezone.utc) if (payload.approved or payload.publish_now) else None),
    )
    _validate_content(post, db)
    db.add(post)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.query(Post).filter(Post.request_key == request_key).first() if request_key else None
        if existing and existing.request_fingerprint == fingerprint:
            return post_response(existing)
        raise HTTPException(409, "Post creation conflicted; refresh before retrying") from None
    db.refresh(post)

    if payload.publish_now:
        dispatch_post(post.id)

    return PostResponse(
        revision=post.revision,
        id=post.id,
        agent_id=post.agent_id,
        page_id=post.page_id,
        content=post.content,
        media_url=post.media_url,
        media_urls=post.media_urls or [],
        content_type=post.content_type,
        post_status=post.post_status,
        error_message=getattr(post, "error_message", None),
        approved=bool(post.approved),
        approved_at=post.approved_at,
        scheduled_time=post.scheduled_time,
        published_time=post.published_time,
    )


@router.patch("/{post_id}", response_model=PostResponse)
def update_post(post_id: int, payload: PostUpdateRequest, db: Session = Depends(get_db)) -> PostResponse:
    post = db.query(Post).filter(Post.id == post_id).with_for_update().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    old_status = post.post_status
    if payload.expected_revision is not None and post.revision != payload.expected_revision:
        raise HTTPException(409, "A newer edit exists; refresh before saving")
    if old_status not in {"draft", "scheduled", "queued", "canceled", "failed"}:
        raise HTTPException(status_code=409, detail="Post cannot be edited after publishing starts; reconcile uncertain results in Facebook")

    if payload.content is not None:
        post.content = payload.content
    if "media_url" in payload.model_fields_set:
        post.media_url = payload.media_url
    if payload.media_urls is not None:
        post.media_urls = payload.media_urls
    if payload.content_type is not None:
        post.content_type = payload.content_type
    if payload.approved is not None:
        post.approved = bool(payload.approved)
        post.approved_at = datetime.now(timezone.utc) if post.approved else None
    if "scheduled_time" in payload.model_fields_set:
        post.scheduled_time = payload.scheduled_time
        if payload.post_status is None and post.post_status in ["draft", "scheduled"]:
            post.post_status = "scheduled" if payload.scheduled_time else "draft"

    if payload.post_status is not None:
        nxt = payload.post_status
        if nxt not in ["draft", "scheduled", "queued", "canceled"]:
            raise HTTPException(status_code=400, detail="Invalid post_status")
        if nxt == "scheduled" and post.scheduled_time is None:
            raise HTTPException(status_code=400, detail="scheduled requires scheduled_time")
        if nxt == "draft":
            post.scheduled_time = None
        post.post_status = nxt

    if post.post_status == "queued" and not post.approved:
        raise HTTPException(status_code=400, detail="Approve the post before queueing")
    if post.post_status in {"queued", "scheduled"} and post.approved:
        _validate_content(post, db)
    else:
        _validate_media(post, db)
    _commit_edit(db, post, old_status)

    if post.post_status == "queued":
        dispatch_post(post.id)

    return PostResponse(
        revision=post.revision,
        id=post.id,
        agent_id=post.agent_id,
        page_id=post.page_id,
        content=post.content,
        media_url=post.media_url,
        media_urls=post.media_urls or [],
        content_type=post.content_type,
        post_status=post.post_status,
        error_message=getattr(post, "error_message", None),
        approved=bool(post.approved),
        approved_at=post.approved_at,
        scheduled_time=post.scheduled_time,
        published_time=post.published_time,
    )


@router.post("/{post_id}/approve")
def approve_post(post_id: int, db: Session = Depends(get_db)) -> dict:
    post = db.query(Post).filter(Post.id == post_id).with_for_update().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post.post_status not in ["draft", "scheduled"]:
        raise HTTPException(status_code=400, detail=f"Cannot approve post in status {post.post_status}")
    old_status = post.post_status
    _validate_content(post, db)
    post.approved = True
    post.approved_at = datetime.now(timezone.utc)
    _commit_edit(db, post, old_status)
    return {"ok": True}
