from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.models.agent import Agent
from backend.models.page import Page
from backend.models.analytics import Analytics
from backend.models.page_metric import PageMetric
from backend.models.post import Post


def follower_growth_over_time(*, db: Session, page_id: int, days: int = 30, user_id: int | None = None) -> list[dict]:
    since = datetime.now(timezone.utc) - timedelta(days=days)

    if user_id is not None and db.query(Page.id).filter(Page.id == page_id, Page.user_id == user_id).first() is None:
        return []

    # SQLite doesn't support date_trunc; use strftime/date instead.
    if db.bind is not None and db.bind.dialect.name == "sqlite":
        day_expr = func.date(PageMetric.timestamp).label("day")
        rows = (
            db.query(
                day_expr,
                func.max(PageMetric.fan_count).label("fan_count"),
            )
            .filter(PageMetric.page_id == page_id)
            .filter(PageMetric.timestamp >= since)
            .group_by(day_expr)
            .order_by(day_expr.asc())
            .all()
        )
    else:
        day_expr = func.date_trunc("day", PageMetric.timestamp).label("day")
        rows = (
            db.query(
                day_expr,
                func.max(PageMetric.fan_count).label("fan_count"),
            )
            .filter(PageMetric.page_id == page_id)
            .filter(PageMetric.timestamp >= since)
            .group_by(day_expr)
            .order_by(day_expr.asc())
            .all()
        )
    return [{"day": (r.day.isoformat() if hasattr(r.day, "isoformat") else str(r.day)), "fan_count": int(r.fan_count)} for r in rows]


def engagement_rate_per_post(*, db: Session, agent_id: int | None = None, limit: int = 50, user_id: int | None = None) -> list[dict]:
    q = db.query(Post).filter(Post.post_status == "published")
    if user_id is not None:
        q = q.join(Agent, Agent.id == Post.agent_id).filter(Agent.user_id == user_id)
    if agent_id is not None:
        q = q.filter(Post.agent_id == agent_id)
    posts = q.order_by(Post.published_time.desc()).limit(limit).all()

    out: list[dict] = []
    for p in posts:
        latest = (
            db.query(Analytics)
            .filter(Analytics.post_id == p.id)
            .order_by(Analytics.timestamp.desc())
            .first()
        )
        out.append(
            {
                "post_id": p.id,
                "platform_post_id": p.platform_post_id,
                "published_time": p.published_time.isoformat() if p.published_time else None,
                "content_type": p.content_type,
                "engagement_rate": float(latest.engagement_rate) if latest else float(p.engagement_score),
                "engagement_points": int(latest.engagement_points) if latest else int(p.engagement_points),
                "impressions": int(latest.impressions) if latest else 0,
            }
        )
    return out


def top_performing_posts(*, db: Session, agent_id: int | None = None, limit: int = 10, user_id: int | None = None) -> list[dict]:
    q = db.query(Post).filter(Post.post_status == "published")
    if user_id is not None:
        q = q.join(Agent, Agent.id == Post.agent_id).filter(Agent.user_id == user_id)
    if agent_id is not None:
        q = q.filter(Post.agent_id == agent_id)
    posts = q.order_by(Post.engagement_points.desc(), Post.published_time.desc()).limit(limit).all()
    return [
        {
            "post_id": p.id,
            "platform_post_id": p.platform_post_id,
            "published_time": p.published_time.isoformat() if p.published_time else None,
            "content_type": p.content_type,
            "engagement_points": int(p.engagement_points),
            "engagement_rate": float(p.engagement_score),
        }
        for p in posts
    ]


def best_performing_content_type(*, db: Session, agent_id: int | None = None, days: int = 30, user_id: int | None = None) -> list[dict]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = db.query(Post).filter(Post.post_status == "published").filter(Post.published_time.isnot(None)).filter(Post.published_time >= since)
    if user_id is not None:
        q = q.join(Agent, Agent.id == Post.agent_id).filter(Agent.user_id == user_id)
    if agent_id is not None:
        q = q.filter(Post.agent_id == agent_id)
    posts = q.all()

    buckets: dict[str, list[int]] = defaultdict(list)
    for p in posts:
        buckets[p.content_type].append(int(p.engagement_points))

    results = []
    for ct, pts in buckets.items():
        avg = sum(pts) / max(len(pts), 1)
        results.append({"content_type": ct, "avg_engagement_points": avg, "posts": len(pts)})
    results.sort(key=lambda x: x["avg_engagement_points"], reverse=True)
    return results
