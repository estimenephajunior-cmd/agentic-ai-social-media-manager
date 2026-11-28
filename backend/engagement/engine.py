from __future__ import annotations

from dataclasses import dataclass

import anyio
from datetime import timedelta
from sqlalchemy.orm import Session

from backend.db.session import SessionLocal
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.models.agent import Agent
from backend.models.agent_action_log import AgentActionLog
from backend.models.comment import Comment
from backend.models.page import Page
from backend.models.post import Post


@dataclass(frozen=True)
class EngagementTickResult:
    agents_processed: int
    posts_liked: int
    comments_liked: int
    comments_pinned: int


def _pin_top_comment(*, db: Session, post: Post) -> int:
    # Internal "pin": mark the highest-like_count comment as pinned for dashboard visibility.
    comments = (
        db.query(Comment)
        .filter(Comment.post_id == post.id)
        .order_by(Comment.like_count.desc(), Comment.id.asc())
        .limit(1)
        .all()
    )
    if not comments:
        return 0
    top = comments[0]
    if top.pinned:
        return 0
    # Unpin others for this post
    db.query(Comment).filter(Comment.post_id == post.id).filter(Comment.pinned.is_(True)).update({"pinned": False})
    top.pinned = True
    db.commit()
    return 1


def _actions_last_hour(*, db: Session, agent_id: int, action_type: str) -> int:
    from datetime import datetime, timezone

    hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    return (
        db.query(AgentActionLog)
        .filter(AgentActionLog.agent_id == agent_id)
        .filter(AgentActionLog.action_type == action_type)
        .filter(AgentActionLog.created_at >= hour_ago)
        .count()
    )


def run_engagement_tick(*, agent_id: int | None = None, user_id: int | None = None, max_agents: int | None = None, max_posts_per_agent: int = 3) -> EngagementTickResult:
    """
    Module 7 Engagement Engine:
    - autolike own posts (best-effort)
    - auto-like top comments (best-effort)
    - pin top comments (internal pin flag)
    """
    db: Session = SessionLocal()
    try:
        q = db.query(Agent).filter(Agent.status == "active")
        if agent_id is not None:
            q = q.filter(Agent.id == agent_id)
        if user_id is not None:
            q = q.filter(Agent.user_id == user_id)
        agents = q.order_by(Agent.id).all() if max_agents is None else q.order_by(Agent.id).limit(max_agents).all()
        posts_liked = 0
        comments_liked = 0
        comments_pinned = 0

        for agent in agents:
            page = db.get(Page, agent.page_id)
            if not page or page.platform != "facebook":
                continue

            # Like the last N published posts.
            posts = (
                db.query(Post)
                .filter(Post.agent_id == agent.id)
                .filter(Post.post_status == "published")
                .order_by(Post.published_time.desc())
                .limit(max_posts_per_agent)
                .all()
            )

            client = build_facebook_mcp_client(page)

            for p in posts:
                # Rate limit likes per hour per agent using action logs.
                likes_used = _actions_last_hour(db=db, agent_id=agent.id, action_type="like_any")
                likes_remaining = max(int(agent.max_likes_per_hour or 0) - likes_used, 0)

                already_liked = db.query(AgentActionLog.id).filter(AgentActionLog.agent_id == agent.id, AgentActionLog.action_type == "like_any", AgentActionLog.target_id == str(p.platform_post_id)).first()
                if agent.autolike_enabled and likes_remaining > 0 and p.platform_post_id and not already_liked:
                    async def _like_post() -> None:
                        await client.like_post(str(p.platform_post_id))

                    try:
                        anyio.run(_like_post)
                        posts_liked += 1
                        db.add(AgentActionLog(agent_id=agent.id, action_type="like_any", target_id=str(p.platform_post_id)))
                        db.commit()
                    except Exception:
                        pass

                # Like top 2 comments (if we have them stored), then internal pin.
                top_comments = (
                    db.query(Comment)
                    .filter(Comment.post_id == p.id)
                    .filter(Comment.reply_status.in_(["pending", "replied"]))
                    .order_by(Comment.like_count.desc(), Comment.id.asc())
                    .limit(2)
                    .all()
                )

                for c in top_comments:
                    likes_used = _actions_last_hour(db=db, agent_id=agent.id, action_type="like_any")
                    likes_remaining = max(int(agent.max_likes_per_hour or 0) - likes_used, 0)
                    already_liked = db.query(AgentActionLog.id).filter(AgentActionLog.agent_id == agent.id, AgentActionLog.action_type == "like_any", AgentActionLog.target_id == str(c.comment_id)).first()
                    if not agent.like_comments_enabled or likes_remaining <= 0 or already_liked:
                        continue

                    async def _like_comment() -> None:
                        await client.like_comment(str(c.comment_id))

                    try:
                        anyio.run(_like_comment)
                        comments_liked += 1
                        db.add(AgentActionLog(agent_id=agent.id, action_type="like_any", target_id=str(c.comment_id)))
                        db.commit()
                    except Exception:
                        pass

                if agent.pin_enabled:
                    # Internal pin based on agent rules.
                    if agent.pin_top_n <= 1:
                        # Existing helper pins the top comment for the post.
                        # Only pin when the top comment meets the min like threshold.
                        top = (
                            db.query(Comment)
                            .filter(Comment.post_id == p.id)
                            .order_by(Comment.like_count.desc(), Comment.id.asc())
                            .first()
                        )
                        if top and int(top.like_count or 0) >= int(agent.pin_min_like_count or 0):
                            comments_pinned += _pin_top_comment(db=db, post=p)

        return EngagementTickResult(
            agents_processed=len(agents),
            posts_liked=posts_liked,
            comments_liked=comments_liked,
            comments_pinned=comments_pinned,
        )
    finally:
        db.close()
