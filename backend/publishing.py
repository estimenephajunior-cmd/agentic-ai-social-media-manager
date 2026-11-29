"""One durable publishing path for API requests, scheduled work and agent cycles.

Queued rows are an outbox: dispatch failures leave them queued for the next tick.
A conditional UPDATE claims a row before any external call. Network ambiguity is
never automatically retried, since Facebook has no general idempotency key.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import anyio
from sqlalchemy import or_

from backend.db.session import SessionLocal
from backend.integrations.facebook.results import FacebookAPIError, require_object_id
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.models.agent import Agent
from backend.models.agent_action_log import AgentActionLog
from backend.models.page import Page
from backend.models.post import Post
from backend.security.guardrails import validate_post

logger = logging.getLogger(__name__)


def dispatch_post(post_id: int) -> bool:
    from backend.workers.tasks import publish_post

    try:
        publish_post.delay(post_id)
        return True
    except Exception:
        logger.exception("Post %s remains queued after dispatch failure", post_id)
        return False


def dispatch_due_posts(*, user_id: int | None = None) -> dict:
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    enqueued = 0
    try:
        all_posts = db.query(Post).join(Agent)
        if user_id is not None:
            all_posts = all_posts.filter(Agent.user_id == user_id)
        manual_now = (Post.post_status == 'queued') & Post.scheduled_time.is_(None)
        q = all_posts.join(Page, Page.id == Post.page_id).filter(
            Page.credential_issue_at.is_(None),
            or_(Agent.status == 'active', (Agent.status == 'paused') & manual_now),
        )
        # An interrupted worker may have published externally. Flag for review,
        # rather than send the post again and risk a duplicate.
        stale_ids = [p.id for p in all_posts.filter(Post.post_status == "publishing", Post.publish_started_at < now - timedelta(minutes=30)).all()]
        if stale_ids:
            db.query(Post).filter(Post.id.in_(stale_ids), Post.post_status == "publishing").update(
                {Post.post_status: "uncertain", Post.error_message: "Publishing interrupted; check Facebook before retrying"}, synchronize_session=False
            )
            db.commit()
        ids = [p.id for p in q.filter(Post.approved.is_(True), Post.platform_post_id.is_(None)).filter(
            or_(Post.post_status == "queued", (Post.post_status == "scheduled") & (Post.scheduled_time <= now))
        ).order_by(Post.scheduled_time.asc(), Post.id.asc()).limit(100).all()]
        for post_id in ids:
            db.query(Post).filter(Post.id == post_id, Post.post_status == "scheduled", Post.approved.is_(True), Post.scheduled_time <= now, Post.platform_post_id.is_(None)).update(
                {Post.post_status: "queued"}, synchronize_session=False
            )
            db.commit()
            # Recheck after the conditional transition: an editor may have
            # canceled or rescheduled this row after the initial due snapshot.
            eligible = db.query(Post.id).filter(
                Post.id == post_id, Post.post_status == "queued", Post.approved.is_(True),
                Post.platform_post_id.is_(None),
                or_(Post.scheduled_time.is_(None), Post.scheduled_time <= now),
            ).first()
            if eligible and dispatch_post(post_id):
                enqueued += 1
        return {"enqueued": enqueued}
    finally:
        db.close()


def publish_prepared_post(post_id: int) -> dict:
    db = SessionLocal()
    try:
        # This compare-and-set also works with SQLite, where FOR UPDATE is ignored.
        claimed = db.query(Post).filter(
            Post.id == post_id, Post.post_status == "queued", Post.approved.is_(True), Post.platform_post_id.is_(None)
        ).update({Post.post_status: "publishing", Post.publish_started_at: datetime.now(timezone.utc)}, synchronize_session=False)
        db.commit()
        if not claimed:
            return {"ok": True, "skipped": True, "reason": "post is not approved and queued, or already claimed"}
        post = db.get(Post, post_id)
        agent = db.get(Agent, post.agent_id)
        page = db.get(Page, post.page_id)
        if page and page.credential_issue_at:
            post.post_status = 'queued'
            post.publish_started_at = None
            post.error_message = 'Reconnect this Page before publishing.'
            db.commit()
            return {'ok': True, 'skipped': True, 'reason': 'Reconnect Page'}
        issues = validate_post(text=post.content or "", guardrails=agent.guardrails or {}) if agent else ["missing agent"]
        try:
            max_chars = max(1, min(63206, int((agent.guardrails or {}).get("max_chars", 63206)))) if agent else 63206
        except (TypeError, ValueError):
            max_chars = 63206
        if len(post.content or "") > max_chars:
            issues.append("content_too_long")
        if agent and agent.status == 'paused' and post.scheduled_time is not None:
            post.post_status = 'scheduled'
            post.publish_started_at = None
            db.commit()
            return {'ok': True, 'skipped': True, 'reason': 'Scheduled publishing is paused'}
        if not agent or agent.status not in {'active', 'paused'} or not page or agent.user_id != page.user_id or agent.page_id != page.id or page.platform != "facebook" or issues or not (post.content or "").strip():
            post.post_status = "failed"
            post.error_message = "Publishing blocked: inactive agent, invalid page, empty content or guardrails"
            db.commit()
            return {"ok": False, "error": post.error_message}
        if post.scheduled_time:
            when = post.scheduled_time
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            if when > datetime.now(timezone.utc):
                post.post_status = "scheduled"
                post.publish_started_at = None
                db.commit()
                return {"ok": True, "skipped": True, "reason": "not due"}
        urls = [str(u) for u in (post.media_urls or []) if u]
        if not urls and post.media_url:
            urls = [post.media_url]
        if post.content_type.startswith("story") and not urls:
            post.post_status = "failed"
            post.error_message = "Story publishing requires an image"
            db.commit()
            return {"ok": False, "error": post.error_message}

        async def send():
            client = build_facebook_mcp_client(page)
            if post.content_type.startswith("story"):
                return await client.post_photo_story_to_facebook(urls[0])
            if len(urls) > 1:
                return await client.post_carousel_to_facebook(urls, post.content)
            if urls:
                return await client.post_image_to_facebook(urls[0], post.content)
            return await client.post_to_facebook(post.content)

        try:
            result = anyio.run(send)
            platform_id = require_object_id(result)
        except Exception as exc:
            post.post_status = "failed" if isinstance(exc, FacebookAPIError) else "uncertain"
            post.error_message = 'Facebook rejected this post. Check the Page connection and post format.' if isinstance(exc, FacebookAPIError) else 'Delivery could not be confirmed. Check Facebook before reconciling.'
            db.commit()
            logger.warning("Publishing post %s ended in %s", post_id, post.post_status)
            return {"ok": False, "error": post.error_message, "status": post.post_status}
        post.platform_post_id = platform_id
        post.post_status = "published"
        post.published_time = datetime.now(timezone.utc)
        post.error_message = None
        db.add(AgentActionLog(agent_id=agent.id, action_type="publish_post", target_id=str(post.id)))
        # Save feed success before optional Story work so a Story failure cannot
        # cause the feed to be sent again.
        db.commit()
        if agent.story_enabled and agent.story_share_all_posts and not post.content_type.startswith("story"):
            try:
                story_url = urls[0] if urls else None
                if not story_url:
                    from backend.media_engine.engine import MediaGenerationEngine
                    from backend.media_engine.models import MediaGenerateRequest
                    asset = MediaGenerationEngine().generate(MediaGenerateRequest(agent_id=agent.id, kind="twitter_style", text=post.content[:520], template=agent.story_template, display_name=agent.name, provider="render", size="1080x1920", return_b64=False))
                    story_url = asset.url
                async def send_story():
                    if agent.story_delay_seconds > 0:
                        await anyio.sleep(min(agent.story_delay_seconds, 300))
                    return await build_facebook_mcp_client(page).post_photo_story_to_facebook(story_url)
                story_id = require_object_id(anyio.run(send_story))
                db.add(AgentActionLog(agent_id=agent.id, action_type="publish_story", target_id=story_id))
                db.commit()
            except Exception:
                logger.exception("Optional Story failed for published post %s", post_id)
        return {"ok": True, "result": result}
    finally:
        db.close()
