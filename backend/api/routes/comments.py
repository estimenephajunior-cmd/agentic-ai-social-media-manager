from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.comment import (
    ApproveReplyRequest,
    CommentResponse,
    SuggestReplyResponse,
    SuggestRepliesBatchRequest,
    SuggestRepliesBatchResponse,
    ReplyReconcileRequest,
)
from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.models import ContentRequest, ViralPostSpec
from backend.db.session import get_db
from backend.models.comment import Comment
from backend.models.post import Post
from backend.models.agent import Agent
from backend.models.page import Page
import anyio
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.models.agent_action_log import AgentActionLog
from backend.engagement.comment_intelligence.publishing import publish_comment_reply
from datetime import datetime, timezone
from backend.models.operations import ReplyAttempt
from pydantic import BaseModel, Field

router = APIRouter()


class ReplyDraftRequest(BaseModel):
    suggested_reply: str = Field(max_length=5000)


@router.patch('/{comment_internal_id}')
def edit_reply(comment_internal_id: int, payload: ReplyDraftRequest, db: Session = Depends(get_db)):
    row = db.get(Comment, comment_internal_id)
    if not row:
        raise HTTPException(404, 'Comment not found')
    changed = db.query(Comment).filter(Comment.id == row.id, Comment.reply_status.in_(['pending', 'review', 'failed'])).update({Comment.suggested_reply: payload.suggested_reply}, synchronize_session=False)
    if not changed:
        raise HTTPException(409, 'Reply is no longer editable')
    db.commit()
    return {'ok': True}


@router.get("", response_model=list[CommentResponse])
def list_comments(agent_id: int | None = None, post_id: int | None = None, limit: int = 50, offset: int = 0, status: str | None = None, q: str | None = None, from_iso: str | None = None, to_iso: str | None = None, db: Session = Depends(get_db)) -> list[CommentResponse]:
    if not 1 <= limit <= 200 or not 0 <= offset <= 100000:
        raise HTTPException(422, 'Invalid pagination')
    query_text = q
    q = db.query(Comment)
    if post_id is not None:
        q = q.filter(Comment.post_id == post_id)
    if agent_id is not None:
        q = q.join(Post, Post.id == Comment.post_id).filter(Post.agent_id == agent_id)
    if status: q = q.filter(Comment.reply_status.in_(status.split(',')))
    if query_text: q = q.filter(Comment.content.ilike('%' + query_text[:200].replace('%', '\\%').replace('_', '\\_') + '%', escape='\\'))
    from backend.api.routes.posts_list import parse_time
    if from_iso: q = q.filter(Comment.created_at >= parse_time(from_iso))
    if to_iso: q = q.filter(Comment.created_at < parse_time(to_iso))
    comments = q.order_by(Comment.id.desc()).offset(offset).limit(limit).all()
    return [
        CommentResponse(
            id=c.id,
            post_id=c.post_id,
            comment_id=c.comment_id,
            parent_comment_id=getattr(c, "parent_comment_id", None),
            author=c.author,
            content=c.content,
            sentiment=c.sentiment,
            reply_status=c.reply_status,
            like_count=c.like_count,
            pinned=bool(c.pinned),
            suggested_reply=c.suggested_reply,
            approved_reply=c.approved_reply,
            platform_reply_id=c.platform_reply_id,
            replied_at=c.replied_at,
            reply_error=c.reply_error,
            created_at=c.created_at,
        )
        for c in comments
    ]


@router.post('/{comment_internal_id}/reconcile')
def reconcile_reply(comment_internal_id: int, payload: ReplyReconcileRequest, db: Session = Depends(get_db)):
    comment = db.query(Comment).filter(Comment.id == comment_internal_id).with_for_update().first()
    if not comment:
        raise HTTPException(404, 'Comment not found')
    if comment.reply_status != 'uncertain':
        raise HTTPException(409, 'Only uncertain replies can be reconciled')
    if payload.outcome == 'replied':
        if not payload.platform_reply_id:
            raise HTTPException(422, 'Provide the reply ID found on Facebook')
        comment.platform_reply_id = payload.platform_reply_id
        comment.replied_at = datetime.now(timezone.utc)
        comment.reply_status = 'replied'
    else:
        if payload.platform_reply_id:
            raise HTTPException(422, 'Do not provide a reply ID for a reply that was not sent')
        comment.reply_status = 'review'
        comment.platform_reply_id = None
    comment.reply_error = None
    comment.reply_started_at = None
    db.query(ReplyAttempt).filter(ReplyAttempt.comment_id == comment.id, ReplyAttempt.status == 'uncertain').update({ReplyAttempt.status: 'reconciled', ReplyAttempt.finished_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return {'ok': True, 'reply_status': comment.reply_status}


@router.post("/{comment_internal_id}/suggest-reply", response_model=SuggestReplyResponse)
def suggest_reply(comment_internal_id: int, db: Session = Depends(get_db)) -> SuggestReplyResponse:
    c = db.get(Comment, comment_internal_id)
    if not c:
        raise HTTPException(status_code=404, detail="Comment not found")

    if c.reply_status not in {'pending', 'review', 'failed'}:
        raise HTTPException(409, 'Reply is no longer editable')

    post = db.get(Post, c.post_id)
    if not post:
        raise HTTPException(status_code=400, detail="Post not found for comment")

    agent = db.get(Agent, post.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Agent not found for post")

    engine = ContentGenerationEngine()
    spec = ViralPostSpec(
        topic=f"Post: {post.content}\n\nUser comment: {c.content}",
        tone=[x for x in [agent.tone or "engaging", agent.writing_style or "", "short"] if x],
    )
    req = ContentRequest(
        agent_id=agent.id,
        platform="facebook",
        content_type="comment_reply",
        spec=spec,
        max_chars=280,
    )
    res = engine.generate(agent=agent, req=req)
    out = res.output or {}
    reply = str(out.get("reply") or "").strip()
    # Replies should not include hashtags; strip them if the model adds any.
    try:
        from backend.content_engine.postprocess import strip_hashtags_from_text

        reply = strip_hashtags_from_text(reply)
    except Exception:
        pass
    if not reply:
        raise HTTPException(status_code=400, detail="Failed to generate reply")

    changed = db.query(Comment).filter(Comment.id == c.id, Comment.reply_status.in_(['pending', 'review', 'failed'])).update({Comment.suggested_reply: reply}, synchronize_session=False)
    if not changed:
        raise HTTPException(409, 'Reply changed while generating the suggestion')
    db.commit()
    return SuggestReplyResponse(comment_id=c.id, suggested_reply=reply)


@router.post("/{comment_internal_id}/approve-reply")
def approve_reply(comment_internal_id: int, payload: ApproveReplyRequest, db: Session = Depends(get_db)) -> dict:
    c = db.get(Comment, comment_internal_id)
    if not c:
        raise HTTPException(status_code=404, detail="Comment not found")

    post = db.get(Post, c.post_id)
    if not post or not post.platform_post_id:
        raise HTTPException(status_code=400, detail="Post not published or missing platform_post_id")

    agent = db.get(Agent, post.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Agent not found for post")

    if c.reply_status in ["replied"] and not payload.replace:
        return {"ok": True, "skipped": True, "reason": "already replied"}

    reply_text = (payload.reply or c.suggested_reply or "").strip()
    # Replies should not include hashtags; strip them if present.
    try:
        from backend.content_engine.postprocess import strip_hashtags_from_text

        reply_text = strip_hashtags_from_text(reply_text)
    except Exception:
        pass
    if not reply_text:
        raise HTTPException(status_code=400, detail="No reply text provided (generate suggestion or provide reply)")

    page = db.get(Page, post.page_id)
    if not page:
        raise HTTPException(status_code=400, detail="Page not found for post")
    if page.credential_issue_at:
        raise HTTPException(409, 'Reconnect the Facebook Page before sending a reply')

    try:
        sent = publish_comment_reply(db=db, agent=agent, page=page, post=post, comment=c, text=reply_text, manual=True, replace=payload.replace)
    except Exception:
        raise HTTPException(status_code=502, detail=c.reply_error or 'Facebook could not confirm the reply. Refresh the comment before retrying.') from None
    if not sent:
        raise HTTPException(status_code=409, detail="Reply blocked by state, guardrails or hourly limit")
    return {"ok": True}


@router.post("/{comment_internal_id}/ignore")
def ignore_comment(comment_internal_id: int, db: Session = Depends(get_db)) -> dict:
    c = db.get(Comment, comment_internal_id)
    if not c:
        raise HTTPException(status_code=404, detail="Comment not found")
    if c.reply_status in {"replying", "uncertain"}:
        raise HTTPException(status_code=409, detail="Cannot ignore a reply already being sent")
    changed = db.query(Comment).filter(Comment.id == c.id, Comment.reply_status == c.reply_status).update({Comment.reply_status: "skipped"}, synchronize_session=False)
    if not changed:
        db.rollback()
        raise HTTPException(status_code=409, detail="Comment changed while ignoring; refresh")
    db.commit()
    return {"ok": True}


@router.post("/suggest-batch", response_model=SuggestRepliesBatchResponse)
def suggest_batch(payload: SuggestRepliesBatchRequest, db: Session = Depends(get_db)) -> SuggestRepliesBatchResponse:
    ids = [int(x) for x in (payload.comment_ids or []) if str(x).isdigit()]
    ids = ids[:25]
    results: list[SuggestReplyResponse] = []
    for cid in ids:
        c = db.get(Comment, cid)
        if not c:
            continue
        if c.suggested_reply and not payload.regenerate:
            results.append(SuggestReplyResponse(comment_id=c.id, suggested_reply=c.suggested_reply))
            continue
        # Reuse the single-item logic.
        r = suggest_reply(comment_internal_id=c.id, db=db)
        results.append(r)
    return SuggestRepliesBatchResponse(results=results)


@router.post("/{comment_internal_id}/pin")
def pin_comment(comment_internal_id: int, db: Session = Depends(get_db)) -> dict:
    c = db.get(Comment, comment_internal_id)
    if not c:
        raise HTTPException(status_code=404, detail="Comment not found")
    # Unpin others for this post (single-pin behavior)
    db.query(Comment).filter(Comment.post_id == c.post_id).filter(Comment.pinned.is_(True)).update({"pinned": False})
    c.pinned = True
    db.commit()
    return {"ok": True}


@router.post("/{comment_internal_id}/unpin")
def unpin_comment(comment_internal_id: int, db: Session = Depends(get_db)) -> dict:
    c = db.get(Comment, comment_internal_id)
    if not c:
        raise HTTPException(status_code=404, detail="Comment not found")
    c.pinned = False
    db.commit()
    return {"ok": True}
