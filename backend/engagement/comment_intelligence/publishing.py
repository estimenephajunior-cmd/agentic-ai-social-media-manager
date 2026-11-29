"""Shared reply approval, duplicate prevention and quota enforcement."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import anyio
from sqlalchemy.orm import Session

from backend.integrations.facebook.results import FacebookAPIError, require_object_id
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.models.agent import Agent
from backend.models.agent_action_log import AgentActionLog
from backend.models.comment import Comment
from backend.models.page import Page
from backend.models.post import Post
from backend.models.operations import ReplyAttempt
from backend.security.guardrails import validate_post


def publish_comment_reply(*, db: Session, agent: Agent, page: Page, post: Post, comment: Comment, text: str, manual: bool = False, replace: bool = False) -> bool:
    if not manual and (not agent.auto_reply_enabled or agent.status != "active" or comment.reply_status != "pending"):
        return False
    if not manual and comment.sentiment in {'complaint', 'criticism', 'spam'}:
        return False
    if comment.reply_status in {"replying", "uncertain"} or (comment.reply_status == "replied" and not replace):
        return False
    if not post.platform_post_id or page.platform != "facebook":
        return False
    from backend.content_engine.postprocess import strip_hashtags_from_text
    text = strip_hashtags_from_text(text).strip()
    if not text or validate_post(text=text, guardrails=agent.guardrails or {}):
        return False
    # Serialize quota reservations for this agent in Postgres. The comment CAS
    # independently prevents duplicate replies on SQLite and across task delivery.
    db.query(Agent).filter(Agent.id == agent.id).update(
        {Agent.max_replies_per_hour: Agent.max_replies_per_hour}, synchronize_session=False
    )
    recent = db.query(AgentActionLog).filter(
        AgentActionLog.agent_id == agent.id,
        AgentActionLog.action_type.in_(["reply_comment", "reply_attempt"]),
        AgentActionLog.created_at >= datetime.now(timezone.utc) - timedelta(hours=1),
    ).count()
    if recent >= max(int(agent.max_replies_per_hour or 0), 0):
        db.rollback()
        return False
    previous_status = comment.reply_status
    previous_reply = comment.platform_reply_id
    claimed = db.query(Comment).filter(Comment.id == comment.id, Comment.reply_status == previous_status).update(
        {Comment.reply_status: "replying", Comment.reply_started_at: datetime.now(timezone.utc), Comment.reply_error: None}, synchronize_session=False
    )
    if not claimed:
        db.rollback()
        return False
    attempt = AgentActionLog(agent_id=agent.id, action_type="reply_attempt", target_id=comment.comment_id)
    db.add(attempt)
    durable = ReplyAttempt(user_id=agent.user_id, comment_id=comment.id)
    db.add(durable)
    db.commit()

    async def send():
        with anyio.fail_after(105):
            client = build_facebook_mcp_client(page)
            if replace and previous_reply:
                # Record the deletion before sending the replacement.
                await client.delete_comment(previous_reply)
                comment.platform_reply_id = None
                db.commit()
            return await client.reply_to_comment(str(post.platform_post_id), comment.comment_id, text)

    try:
        reply_id = require_object_id(anyio.run(send))
    except Exception as exc:
        comment.reply_status = "failed" if isinstance(exc, FacebookAPIError) else "uncertain"
        comment.reply_error = 'Facebook rejected the reply' if isinstance(exc, FacebookAPIError) else 'Delivery could not be confirmed. Check Facebook before reconciling.'
        durable.status = comment.reply_status
        durable.error = comment.reply_error
        durable.finished_at = datetime.now(timezone.utc)
        db.commit()
        raise
    comment.reply_status = "replied"
    comment.approved_reply = text
    comment.replied_at = datetime.now(timezone.utc)
    comment.platform_reply_id = reply_id
    comment.reply_error = None
    durable.status = 'replied'
    durable.finished_at = datetime.now(timezone.utc)
    attempt.action_type = "reply_comment"
    db.commit()
    return True


def recover_interrupted_replies(db: Session, user_id: int | None = None) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=15)
    owned_posts = db.query(Post.id).join(Agent, Agent.id == Post.agent_id)
    if user_id is not None:
        owned_posts = owned_posts.filter(Agent.user_id == user_id)
    ids = [row.id for row in db.query(Comment).filter(Comment.post_id.in_(owned_posts), Comment.reply_status == 'replying', (Comment.reply_started_at < cutoff) | Comment.reply_started_at.is_(None)).all()]
    if not ids:
        return 0
    changed = db.query(Comment).filter(Comment.id.in_(ids), Comment.reply_status == 'replying').update({Comment.reply_status: 'uncertain', Comment.reply_error: 'Worker interrupted; check Facebook before retrying.'}, synchronize_session=False)
    db.query(ReplyAttempt).filter(ReplyAttempt.comment_id.in_(ids), ReplyAttempt.status == 'sending').update({ReplyAttempt.status: 'uncertain', ReplyAttempt.error: 'Worker interrupted', ReplyAttempt.finished_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return changed
