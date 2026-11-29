from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any

import anyio
from sqlalchemy.orm import Session

from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.models import ContentRequest, ViralPostSpec
from backend.db.session import SessionLocal
from backend.engagement.comment_intelligence.replies import ReplyContext, generate_reply_template
from backend.engagement.comment_intelligence.sentiment import classify_comment
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.models.agent import Agent
from backend.models.comment import Comment
from backend.models.page import Page
from backend.models.post import Post
from backend.models.agent_action_log import AgentActionLog
from backend.engagement.comment_intelligence.publishing import publish_comment_reply
import logging

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CommentPipelineResult:
    fetched: int
    classified: int
    replied: int
    skipped_spam: int


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_fb_time(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        # Facebook commonly returns RFC3339/ISO8601 like "2026-03-16T01:23:45+0000"
        # Normalize +0000 to +00:00 for fromisoformat compatibility.
        t = s.replace("Z", "+00:00")
        if t.endswith("+0000"):
            t = t[:-5] + "+00:00"
        return datetime.fromisoformat(t)
    except Exception:
        return None


def sync_recent_page_posts(*, db: Session, agent: Agent, page: Page, limit: int = 10, lookback_days: int = 14) -> int:
    """
    Best-effort: pull recent page posts from Facebook and ensure they exist in our DB.

    This allows comment auto-replies to work even for posts that were published outside this app
    (as long as we can read them via MCP).
    """
    if page.platform != "facebook":
        return 0

    cutoff = _utcnow() - timedelta(days=int(lookback_days))

    async def _run() -> dict[str, Any]:
        client = build_facebook_mcp_client(page)
        return await client.get_page_posts()

    raw = anyio.run(_run)
    if not isinstance(raw, dict):
        return 0

    created = 0
    for item in (raw.get("data") or [])[:limit]:
        if not isinstance(item, dict):
            continue
        pid = item.get("id")
        if not pid:
            continue
        pid = str(pid)

        exists = db.query(Post).filter(Post.platform_post_id == pid).first()
        if exists:
            continue

        msg = str(item.get("message") or "").strip()
        # Some posts might not have message; keep a placeholder so comments can still be tracked.
        if not msg:
            msg = "[External post]"

        published_time = _parse_fb_time(item.get("created_time"))
        if published_time and published_time.tzinfo is None:
            published_time = published_time.replace(tzinfo=timezone.utc)
        if published_time and published_time < cutoff:
            continue

        media_url = None
        full_picture = item.get("full_picture") or item.get("fullPicture")
        if isinstance(full_picture, str) and full_picture.startswith("http"):
            media_url = full_picture

        db.add(
            Post(
                agent_id=agent.id,
                page_id=page.id,
                content=msg,
                media_url=media_url,
                content_type="external",
                platform_post_id=pid,
                post_status="published",
                approved=True,
                approved_at=_utcnow(),
                published_time=published_time or _utcnow(),
            )
        )
        created += 1

    if created:
        db.commit()
    return created


def fetch_and_store_comments(*, db: Session, post: Post, page: Page, max_comments: int = 50) -> int:
    """
    Fetch comments from the platform (facebook) for a given internal post.
    Store only new comment ids.
    """
    if page.platform != "facebook":
        return 0
    if not post.platform_post_id:
        return 0

    async def _run() -> dict[str, Any]:
        client = build_facebook_mcp_client(page)
        return await client.get_post_comments(str(post.platform_post_id))

    raw = anyio.run(_run)
    created = 0
    if not isinstance(raw, dict):
        return 0

    def _flatten_comments(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            out.append(it)
            replies = it.get("comments")
            if isinstance(replies, dict):
                for r in (replies.get("data") or []):
                    if isinstance(r, dict):
                        out.append(r)
        return out

    flat = _flatten_comments([x for x in (raw.get("data") or []) if isinstance(x, dict)])

    own_reply_ids = {str(r[0]) for r in db.query(Comment.platform_reply_id).filter(Comment.platform_reply_id.isnot(None)).all()}
    seen_ids = set()
    for c in flat[:max_comments]:
        comment_id = c.get("id")
        message = c.get("message") or ""
        if not comment_id or not message:
            continue
        author_id = str((c.get("from") or {}).get("id") or "") if isinstance(c.get("from"), dict) else ""
        if str(comment_id) in seen_ids:
            continue
        if author_id == str(page.page_id) or str(comment_id) in own_reply_ids:
            existing_own = db.query(Comment).filter(Comment.comment_id == str(comment_id)).first()
            if existing_own and existing_own.reply_status in {"pending", "failed"}:
                existing_own.reply_status = "skipped"
                db.commit()
            continue
        seen_ids.add(str(comment_id))
        like_count = 0
        try:
            like_count = int(c.get("like_count") or 0)
        except Exception:
            like_count = 0

        existing = db.query(Comment).filter(Comment.comment_id == str(comment_id)).first()
        if existing:
            # Update like_count opportunistically for engagement ranking.
            if existing.like_count != like_count:
                existing.like_count = like_count
                db.commit()
            continue

        author = None
        if isinstance(c.get("from"), dict):
            author = c["from"].get("name")

        parent_id = None
        if isinstance(c.get("parent"), dict) and c["parent"].get("id"):
            parent_id = str(c["parent"]["id"])

        db.add(
            Comment(
                post_id=post.id,
                comment_id=str(comment_id),
                parent_comment_id=parent_id,
                author=author,
                content=message,
                sentiment=None,
                reply_status="pending",
                like_count=like_count,
            )
        )
        created += 1

    if created:
        db.commit()
    return created


def classify_pending_comments(*, db: Session, post_id: int, max_to_classify: int = 100) -> tuple[int, int]:
    """
    Classify sentiment for pending comments on a post.
    Returns (classified, skipped_spam).
    """
    pending = (
        db.query(Comment)
        .filter(Comment.post_id == post_id)
        .filter(Comment.sentiment.is_(None))
        .filter(Comment.reply_status == "pending")
        .order_by(Comment.id.asc())
        .limit(max_to_classify)
        .all()
    )

    classified = 0
    skipped_spam = 0
    for c in pending:
        cat = classify_comment(c.content)
        c.sentiment = 'criticism' if cat == 'complaint' else cat
        classified += 1
        if cat == "spam":
            skipped_spam += 1
            c.reply_status = "skipped"
        elif cat == 'complaint':
            c.reply_status = 'review'
    if classified:
        db.commit()
    return classified, skipped_spam


def reply_to_pending_comments(*, db: Session, agent: Agent, page: Page, post: Post, max_replies: int = 15) -> int:
    """
    Generate and publish replies for pending comments (non-spam).
    """
    if page.platform != "facebook" or not post.platform_post_id:
        return 0

    if not agent.auto_reply_enabled:
        return 0

    # Enforce per-agent reply rate limit (max replies per hour).
    hour_ago = _utcnow() - timedelta(hours=1)
    recent = (
        db.query(AgentActionLog)
        .filter(AgentActionLog.agent_id == agent.id)
        .filter(AgentActionLog.action_type == "reply_comment")
        .filter(AgentActionLog.created_at >= hour_ago)
        .count()
    )
    remaining = max(int(agent.max_replies_per_hour or 0) - int(recent), 0)
    if remaining <= 0:
        return 0

    pending = (
        db.query(Comment)
        .filter(Comment.post_id == post.id)
        .filter(Comment.reply_status == "pending")
        .order_by(Comment.id.asc())
        .limit(min(max_replies, remaining))
        .all()
    )

    if not pending:
        return 0

    try:
        engine = ContentGenerationEngine()
    except RuntimeError:
        engine = None
    replied = 0
    ctx = ReplyContext(
        agent_name=agent.name or "",
        personality=agent.personality or "",
        tone=agent.tone or "",
        writing_style=agent.writing_style or "",
        engagement_style=agent.engagement_style or "",
    )

    for c in pending:
        category = c.sentiment or classify_comment(c.content)
        if category == "spam":
            c.reply_status = "skipped"
            continue
        if category in {'complaint', 'criticism'}:
            c.sentiment = 'criticism'
            c.reply_status = 'review'
            continue

        # Baseline safe reply
        template = generate_reply_template(c.sentiment or "positive", c.content, ctx)
        reply_text = template

        # Build thread context (reply chains). If the user replies to our reply, include that.
        thread_lines: list[str] = []
        try:
            if getattr(c, "parent_comment_id", None):
                parent = db.query(Comment).filter(Comment.post_id == post.id).filter(Comment.comment_id == c.parent_comment_id).first()
                if parent:
                    thread_lines.append(f"Parent comment ({parent.author or 'user'}): {parent.content}")
                    if parent.approved_reply:
                        thread_lines.append(f"Our reply: {parent.approved_reply}")
                else:
                    # If parent is our platform reply id, find the original comment we replied to.
                    orig = db.query(Comment).filter(Comment.post_id == post.id).filter(Comment.platform_reply_id == c.parent_comment_id).first()
                    if orig:
                        thread_lines.append(f"Original comment ({orig.author or 'user'}): {orig.content}")
                        if orig.approved_reply:
                            thread_lines.append(f"Our reply: {orig.approved_reply}")
        except Exception:
            thread_lines = []

        # LLM upgrade: use the content engine to produce a better reply if provider is configured.
        try: 
            spec = ViralPostSpec( 
                topic=( 
                    f"Post: {post.content}\n\n" 
                    + (("Thread:\n" + "\n".join(thread_lines) + "\n\n") if thread_lines else "")
                    + f"User comment: {c.content}\n\n" 
                    f"Comment category: {c.sentiment or 'unknown'}\n" 
                    f"Engagement style: {agent.engagement_style or ''}" 
                ), 
                tone=[x for x in [agent.tone or "engaging", agent.writing_style or "", "short"] if x], 
            ) 
            req = ContentRequest(
                agent_id=agent.id,
                platform="facebook",
                content_type="comment_reply",
                spec=spec,
                max_chars=280,
            )
            if engine is None:
                raise RuntimeError("No text provider configured")
            res = engine.generate(agent=agent, req=req) 
            out = res.output or {} 
            if isinstance(out, dict) and out.get("reply"): 
                reply_text = str(out["reply"]).strip() or reply_text 
        except Exception: 
            # Keep the template reply. 
            pass 

        # Replies should not include hashtags; strip if present.
        try:
            from backend.content_engine.postprocess import strip_hashtags_from_text

            reply_text = strip_hashtags_from_text(reply_text)
        except Exception:
            pass

        if not reply_text:
            c.reply_status = "skipped"
            continue

        try:
            if publish_comment_reply(db=db, agent=agent, page=page, post=post, comment=c, text=reply_text):
                replied += 1
        except Exception:
            logger.exception("Reply failed for comment %s", c.id)

    db.commit()
    return replied


def run_comment_pipeline_for_agent(*, agent_id: int, max_posts: int = 10) -> CommentPipelineResult:
    db = SessionLocal()
    fetched = 0
    classified = 0
    replied = 0
    skipped_spam = 0
    try:
        agent = db.get(Agent, agent_id)
        if not agent or agent.status != "active":
            return CommentPipelineResult(0, 0, 0, 0)
        from backend.engagement.comment_intelligence.publishing import recover_interrupted_replies
        recover_interrupted_replies(db, user_id=agent.user_id)

        page = db.get(Page, agent.page_id)
        if not page or page.credential_issue_at:
            return CommentPipelineResult(0, 0, 0, 0)

        # Sync some recent page posts into our DB so auto-replies can work on "external" posts too.
        try:
            # Best-effort: cover "someone commented on an older/manual post" scenarios.
            # Higher values cost more Graph/MCP calls, but reduce "why didn't it reply?" confusion.
            sync_recent_page_posts(db=db, agent=agent, page=page, limit=25, lookback_days=30)
        except Exception:
            logger.exception("External post sync failed for agent %s", agent_id)

        posts = (
            db.query(Post)
            .filter(Post.agent_id == agent.id)
            .filter(Post.post_status == "published")
            .order_by(Post.published_time.desc())
            .limit(max_posts)
            .all()
        )

        for p in posts:
            try:
                fetched += fetch_and_store_comments(db=db, post=p, page=page)
                c_count, spam_count = classify_pending_comments(db=db, post_id=p.id)
                classified += c_count
                skipped_spam += spam_count
                replied += reply_to_pending_comments(db=db, agent=agent, page=page, post=p)
            except Exception:
                db.rollback()
                logger.exception("Comment pipeline failed for post %s", p.id)

        return CommentPipelineResult(fetched, classified, replied, skipped_spam)
    finally:
        db.close()
