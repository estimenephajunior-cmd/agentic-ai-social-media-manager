from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import anyio
import logging
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.db.session import SessionLocal
from backend.engagement.scoring import engagement_points
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.models.agent import Agent
from backend.models.analytics import Analytics
from backend.models.page import Page
from backend.models.page_metric import PageMetric
from backend.models.post import Post


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CollectorResult:
    pages_sampled: int
    posts_sampled: int
    analytics_rows_written: int


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def collect_page_fans(*, db: Session, user_id: int | None = None) -> int:
    """
    Collect fan_count for all pages (facebook only for now).
    """
    q = db.query(Page)
    if user_id is not None:
        q = q.filter(Page.user_id == user_id)
    pages = q.all()
    sampled = 0
    for page in pages:
        if page.platform != "facebook" or page.credential_issue_at:
            continue

        async def _fans() -> dict[str, int]:
            client = build_facebook_mcp_client(page)
            return await client.get_page_audience_counts()

        try:
            audience = anyio.run(_fans)
            fan_count = audience['fan_count']
        except Exception as exc:
            logger.warning("Page metrics collection failed for page %s (%s)", page.id, type(exc).__name__)
            continue

        db.add(PageMetric(page_id=page.id, fan_count=fan_count, followers_count=audience.get('followers_count')))
        db.commit()
        sampled += 1
    return sampled


def collect_post_metrics(*, db: Session, lookback_days: int = 7, limit: int = 50, user_id: int | None = None) -> tuple[int, int]:
    """
    Collect post reach + engagement metrics and write Analytics snapshots.
    """
    now = _utcnow()
    since = now - timedelta(days=lookback_days)
    # Oldest-sampled posts first: a busy page cannot starve the rest of the lookback window.
    last_sample = select(func.max(Analytics.timestamp)).where(Analytics.post_id == Post.id).correlate(Post).scalar_subquery()
    q = db.query(Post)
    if user_id is not None:
        q = q.join(Agent, Agent.id == Post.agent_id).filter(Agent.user_id == user_id)
    posts = (
        q
        .filter(Post.post_status == "published")
        .filter(Post.published_time.isnot(None))
        .filter(Post.published_time >= since)
        .order_by(last_sample.asc().nullsfirst(), Post.published_time.desc())
        .limit(limit)
        .all()
    )

    posts_sampled = 0
    rows_written = 0
    for post in posts:
        if not post.platform_post_id:
            continue
        page = db.get(Page, post.page_id)
        if not page or page.platform != "facebook" or page.credential_issue_at:
            continue

        async def _metrics() -> dict[str, Any]:
            client = build_facebook_mcp_client(page)
            shares = await client.get_post_share_count(str(post.platform_post_id))
            reactions = await client.get_post_reactions_breakdown(str(post.platform_post_id))
            comment_count = await client.get_number_of_comments(str(post.platform_post_id))
            impressions = await client.get_post_impressions(str(post.platform_post_id))
            return {
                "shares": shares,
                "reactions": reactions,
                "comment_count": comment_count,
                "impressions": impressions,
            }

        try:
            m = anyio.run(_metrics)
        except Exception as exc:
            logger.warning("Post metrics collection failed for post %s (%s)", post.id, type(exc).__name__)
            continue

        likes = 0
        if isinstance(m.get("reactions"), dict):
            try:
                likes = int(m["reactions"].get("post_reactions_like_total") or 0)
            except Exception:
                likes = 0
        comments = int(m.get("comment_count") or 0)
        shares = int(m.get("shares") or 0)

        impressions = None
        imp_raw = m.get("impressions")
        if isinstance(imp_raw, dict) and "data" in imp_raw:
            for item in imp_raw.get("data") or []:
                if not isinstance(item, dict) or item.get("name") != "post_impressions":
                    continue
                values = item.get('values')
                first = values[0] if isinstance(values, list) and values else None
                val = first.get('value') if isinstance(first, dict) else None
                if type(val) is int and val >= 0:
                    impressions = val
                break

        if impressions is None:
            logger.warning('No impressions measurement available for post %s', post.id)
            continue

        points = engagement_points(likes=likes, comments=comments, shares=shares)
        engagement_rate = float((likes + comments + shares) / impressions) if impressions > 0 else 0.0

        db.add(
            Analytics(
                post_id=post.id,
                likes=likes,
                comments=comments,
                shares=shares,
                impressions=impressions,
                engagement_rate=engagement_rate,
                engagement_points=points,
            )
        )
        post.engagement_score = engagement_rate
        post.engagement_points = points
        db.commit()

        posts_sampled += 1
        rows_written += 1

    return posts_sampled, rows_written


def run_collector(user_id: int | None = None) -> CollectorResult:
    db = SessionLocal()
    try:
        pages_sampled = collect_page_fans(db=db, user_id=user_id)
        posts_sampled, rows_written = collect_post_metrics(db=db, user_id=user_id)
        return CollectorResult(
            pages_sampled=pages_sampled,
            posts_sampled=posts_sampled,
            analytics_rows_written=rows_written,
        )
    finally:
        db.close()

