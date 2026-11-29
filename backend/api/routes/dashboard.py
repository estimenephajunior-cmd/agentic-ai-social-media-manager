from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.analytics.queries import follower_growth_over_time
from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.comment import Comment
from backend.models.page import Page
from backend.models.post import Post
from backend.models.topic import Topic
from backend.models.topic_source import TopicSource
from backend.models.draft import Draft
from backend.models.user import User

router = APIRouter()


@router.get("/overview")
def overview(user_id: int, days: int = 30, db: Session = Depends(get_db)) -> dict:
    """
    Dashboard overview metrics for the web UI.
    """
    pages_connected = db.query(Page).filter(Page.user_id == user_id).count()
    active_agents = db.query(Agent).filter(Agent.user_id == user_id).filter(Agent.status == "active").count()

    now = datetime.now(timezone.utc)
    user = db.get(User, user_id)
    local_now = now.astimezone(ZoneInfo(user.timezone)) if user else now
    start_of_day = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    posts_published_today = (
        db.query(Post)
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Post.post_status == "published")
        .filter(Post.published_time.isnot(None))
        .filter(Post.published_time >= start_of_day)
        .count()
    )

    comments_replied_today = (
        db.query(Comment)
        .join(Post, Post.id == Comment.post_id)
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Comment.reply_status == "replied")
        .filter(Comment.replied_at >= start_of_day)
        .count()
    )

    total_posts = (
        db.query(func.count(Post.id))
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .scalar()
        or 0
    )

    total_comments_replied = (
        db.query(func.count(Comment.id))
        .join(Post, Post.id == Comment.post_id)
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Comment.reply_status == "replied")
        .scalar()
        or 0
    )

    scheduled_posts_upcoming = (
        db.query(func.count(Post.id))
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Post.post_status == "scheduled")
        .filter(Post.scheduled_time.isnot(None))
        .filter(Post.scheduled_time > now)
        .scalar()
        or 0
    )

    pending_comments = (
        db.query(func.count(Comment.id))
        .join(Post, Post.id == Comment.post_id)
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Comment.reply_status.in_(["pending", "review"]))
        .scalar()
        or 0
    )

    topic_sources = (
        db.query(func.count(TopicSource.id))
        .join(Agent, Agent.id == TopicSource.agent_id)
        .filter(Agent.user_id == user_id)
        .scalar()
        or 0
    )
    topics_new = (
        db.query(func.count(Topic.id))
        .join(Agent, Agent.id == Topic.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Topic.status == "new")
        .scalar()
        or 0
    )

    pending_post_approvals = (
        db.query(func.count(Post.id))
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Post.post_status == "scheduled")
        .filter(Post.approved == False)  # noqa: E712
        .scalar()
        or 0
    )

    pending_drafts = (
        db.query(func.count(Draft.id))
        .join(Agent, Agent.id == Draft.agent_id)
        .filter(Agent.user_id == user_id)
        .filter(Draft.status == "pending")
        .scalar()
        or 0
    )

    # Follower growth series: for MVP, pick the first page for this user.
    page = db.query(Page).filter(Page.user_id == user_id).order_by(Page.id.asc()).first()
    follower_series = follower_growth_over_time(db=db, page_id=page.id, days=days) if page else []
    measured_followers = follower_growth_over_time(db=db, page_id=page.id, days=days, followers=True) if page else []

    return {
        "user_id": user_id,
        "pages_connected": pages_connected,
        "active_agents": active_agents,
        "total_posts": int(total_posts),
        "scheduled_posts_upcoming": int(scheduled_posts_upcoming),
        "posts_published_today": posts_published_today,
        "comments_replied_today": comments_replied_today,
        "total_comments_replied": int(total_comments_replied),
        "pending_comments": int(pending_comments),
        "topic_sources": int(topic_sources),
        "topics_new": int(topics_new),
        "pending_post_approvals": int(pending_post_approvals),
        "pending_drafts": int(pending_drafts),
        "follower_growth": follower_series,
        "followers_series": measured_followers,
    }


@router.get("/top-comments")
def top_comments(user_id: int, limit: int = 15, db: Session = Depends(get_db)) -> dict:
    rows = (
        db.query(Comment, Post, Agent)
        .join(Post, Post.id == Comment.post_id)
        .join(Agent, Agent.id == Post.agent_id)
        .filter(Agent.user_id == user_id)
        .order_by(Comment.like_count.desc(), Comment.id.desc())
        .limit(min(limit, 50))
        .all()
    )
    out = []
    for c, p, a in rows:
        out.append(
            {
                "comment_internal_id": c.id,
                "comment_id": c.comment_id,
                "post_id": p.id,
                "agent_id": a.id,
                "agent_name": a.name,
                "author": c.author,
                "content": c.content,
                "like_count": int(c.like_count or 0),
                "pinned": bool(c.pinned),
                "reply_status": c.reply_status,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
        )
    return {"rows": out}
