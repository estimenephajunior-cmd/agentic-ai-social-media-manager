from __future__ import annotations

from datetime import datetime, timezone
import random
import logging

logger = logging.getLogger(__name__)

import anyio
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from backend.agents.workflow import build_agent_cycle_graph
from backend.db.session import SessionLocal
from backend.integrations.facebook.service import build_facebook_mcp_client
from backend.models.agent import Agent
from backend.models.page import Page
from backend.models.user import User
from backend.models.post import Post
from backend.scheduler.policy import ScheduleConfig, compute_next_slots
from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.generator import pick_content_category
from backend.content_engine.models import ContentRequest, ViralPostSpec
from backend.media_engine.engine import MediaGenerationEngine
from backend.media_engine.models import MediaGenerateRequest
from backend.security.guardrails import validate_post
from backend.topics.service import claim_next_topic
from backend.engagement.comment_intelligence.pipeline import run_comment_pipeline_for_agent
from backend.engagement.engine import run_engagement_tick
from backend.analytics.collector import run_collector
from celery import group

from backend.workers.celery_app import celery_app


_AGENT_CYCLE_GRAPH = build_agent_cycle_graph()


@celery_app.task(name="agent_engine.run_cycle")
def run_agent_cycle(agent_id: int) -> dict:
    """
    Run one agent workflow loop iteration:
    generate content (if due) -> publish -> monitor -> reply -> analyze -> adjust.
    """
    # Make sure the agent exists before invoking the graph.
    db: Session = SessionLocal()
    try:
        agent = db.get(Agent, agent_id)
        if not agent:
            return {"ok": False, "error": f"agent {agent_id} not found"}
        if agent.status != "active":
            return {"ok": True, "skipped": True, "reason": f"agent status={agent.status}"}
        page = db.get(Page, agent.page_id)
        if not page or page.platform != 'facebook' or page.user_id != agent.user_id:
            return {'ok': True, 'skipped': True, 'reason': 'Connect a Facebook Page before running this agent'}
    finally:
        db.close()

    try:
        # LangGraph invoke runs synchronously in this worker process.
        state = _AGENT_CYCLE_GRAPH.invoke({"agent_id": agent_id})
        return {"ok": True, "state": state}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@celery_app.task(name="scheduler.tick")
def scheduler_tick(user_id: int | None = None) -> dict:
    """
    Module 5 scheduler tick:
    1) ensure upcoming scheduled posts exist for active agents
    2) enqueue scheduled posts that are due for publishing
    """
    # Refresh topic sources (RSS) so agents don't stall when they run out of topics.
    try:
        from backend.db.session import SessionLocal
        from backend.models.topic_source import TopicSource
        from backend.topics.rss import ingest_rss_for_source

        db = SessionLocal()
        try:
            sources_q = db.query(TopicSource).join(Agent, Agent.id == TopicSource.agent_id).filter(Agent.status == 'active')
            if user_id is not None:
                sources_q = sources_q.filter(Agent.user_id == user_id)
            sources = (
                sources_q
                .filter(TopicSource.kind == "rss")
                .filter(TopicSource.enabled == True)  # noqa: E712
                .order_by(TopicSource.id)
                .all()
            )
            for s in sources:
                ingest_rss_for_source(db=db, source=s, max_items=40)
        finally:
            db.close()
    except Exception:
        pass

    try:
        from backend.dev.heartbeat import mark_start, mark_finish

        mark_start("scheduler.tick")
    except Exception:
        mark_start = None  # type: ignore[assignment]
        mark_finish = None  # type: ignore[assignment]

    try:
        ensured = ensure_scheduled_queue(user_id=user_id)
        published = publish_due_scheduled_posts(user_id=user_id)
        out = {"ok": True, "ensured": ensured, "published": published}
        try:
            if mark_finish:
                mark_finish("scheduler.tick", ok=True, meta=out)
        except Exception:
            pass
        return out
    except Exception as e:
        try:
            if mark_finish:
                mark_finish("scheduler.tick", ok=False, error=str(e))
        except Exception:
            pass
        raise


@celery_app.task(name="content_generator_worker.tick")
def content_generator_worker_tick() -> dict:
    """
    Create/queue next posts (generation step only).
    """
    ensured = ensure_scheduled_queue()
    return {"ok": True, "ensured": ensured}


@celery_app.task(name="post_scheduler_worker.tick")
def post_scheduler_worker_tick() -> dict:
    """
    Publish scheduled posts that are due.
    """
    published = publish_due_scheduled_posts()
    from backend.engagement.comment_intelligence.publishing import recover_interrupted_replies
    with SessionLocal() as db:
        uncertain_replies = recover_interrupted_replies(db)
    return {"ok": True, "published": published, "uncertain_replies": uncertain_replies}


def _normalize_schedule(agent: Agent, account_timezone: str | None = None) -> ScheduleConfig:
    cfg = agent.posting_schedule or {}
    if not isinstance(cfg, dict):
        cfg = {}
    typ = str(cfg.get("type") or "frequency")
    inherited = account_timezone if cfg.get('timezone_mode') == 'account' else None
    tz = str(cfg.get("timezone") or inherited or "UTC")
    if typ == "custom":
        times = cfg.get("times") if isinstance(cfg.get("times"), list) else None
        return ScheduleConfig(type="custom", timezone=tz, times=[str(x) for x in (times or [])])
    posts_per_day = int(cfg.get("posts_per_day") or agent.posting_frequency or 1)
    return ScheduleConfig(type="frequency", timezone=tz, posts_per_day=posts_per_day)


def ensure_scheduled_queue(*, horizon_hours: int = 36, buffer_posts: int = 5, agent_id: int | None = None, user_id: int | None = None) -> dict:
    """
    Create scheduled posts ahead of time for each active agent.
    """
    now = datetime.now(timezone.utc)
    db: Session = SessionLocal()
    from datetime import timedelta
    created_total = 0
    skipped_no_topics = 0
    blocked_guardrails = 0
    generation_errors = 0
    try:
        # Retain expired rows for audit and do not reuse their IDs. An old worker
        # can only finalize the exact still-active reservation it originally held.
        stale = db.query(Post).filter(
            Post.post_status == "generating",
            (Post.publish_started_at.is_(None)) | (Post.publish_started_at < now - timedelta(minutes=30)),
        )
        if agent_id is not None:
            stale = stale.filter(Post.agent_id == agent_id)
        if user_id is not None:
            stale = stale.filter(Post.agent_id.in_(db.query(Agent.id).filter(Agent.user_id == user_id)))
        stale.update({
            Post.post_status: "failed", Post.generation_key: None,
            Post.content: "", Post.approved: False,
            Post.error_message: "Generation reservation expired; a later tick will generate upcoming slots",
        }, synchronize_session=False)
        db.commit()
        agents_q = db.query(Agent).join(Page, Page.id == Agent.page_id).filter(
            Agent.status == "active", Page.platform == 'facebook', Page.user_id == Agent.user_id, Page.credential_issue_at.is_(None)
        )
        if agent_id is not None:
            agents_q = agents_q.filter(Agent.id == agent_id)
        if user_id is not None:
            agents_q = agents_q.filter(Agent.user_id == user_id)
        agents = agents_q.order_by(Agent.id).all()
        if not agents:
            return {'created': 0, 'skipped_no_topics': 0, 'blocked_guardrails': 0, 'generation_errors': 0}
        engine = ContentGenerationEngine()
        media_engine = MediaGenerationEngine()
        for agent in agents:
            # Count future scheduled posts.
            future = (
                db.query(Post)
                .filter(Post.agent_id == agent.id)
                .filter(Post.post_status.in_(["scheduled", "queued", "generating"]))
                .filter(Post.scheduled_time.isnot(None))
                .filter(Post.scheduled_time > now)
                .order_by(Post.scheduled_time.asc())
                .all()
            )

            if len(future) >= buffer_posts:
                continue

            owner = db.get(User, agent.user_id)
            cfg = _normalize_schedule(agent, owner.timezone if owner else None)
            slots = compute_next_slots(cfg, now_utc=now, horizon_hours=horizon_hours)

            # Avoid duplicates: existing scheduled times (minute precision).
            existing_minutes = set()
            for p in future:
                if p.scheduled_time:
                    existing_minutes.add((p.scheduled_time.replace(tzinfo=timezone.utc) if p.scheduled_time.tzinfo is None else p.scheduled_time).replace(second=0, microsecond=0))

            needed = buffer_posts - len(future)
            for slot in slots:
                if needed <= 0:
                    break
                slot_min = slot.replace(second=0, microsecond=0)
                if slot_min in existing_minutes:
                    continue

                generation_key = f"{agent.id}:{slot_min.isoformat()}"
                lease_started = datetime.now(timezone.utc)
                reserved = Post(agent_id=agent.id, page_id=agent.page_id, content="[Generating]", post_status="generating", scheduled_time=slot, generation_key=generation_key, publish_started_at=lease_started, approved=False)
                try:
                    db.add(reserved)
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    continue
                reservation_id = reserved.id
                used_topic_ids_claimed = []
                completed = False
                try:
                    # Generate a draft (Module 3). Prefer scanning multiple RSS items and merging related headlines.
                    used_topic_ids: list[int] = []
                    used_topic_ids_claimed: list[int] = []
                    topic = ""
                    try:
                        from backend.topics.service import claim_and_bundle_latest

                        bundle = claim_and_bundle_latest(db=db, agent_id=agent.id, batch_limit=20, max_selected=4)
                        if bundle and bundle.selected:
                            topic = bundle.bundle_text
                            used_topic_ids = [int(t.id) for t in bundle.selected]
                            used_topic_ids_claimed = [int(x) for x in (bundle.claimed_selected_ids or [])]
                    except Exception:
                        bundle = None

                    if not used_topic_ids:
                        try:
                            topic_row = claim_next_topic(db=db, agent_id=agent.id)
                        except Exception:
                            generation_errors += 1
                            continue
                        if not topic_row:
                            skipped_no_topics += 1
                            continue
                        topic = topic_row.title
                        used_topic_ids = [int(topic_row.id)]
                        used_topic_ids_claimed = [int(topic_row.id)]

                    # Pick a content type for this slot.
                    mix = agent.content_mix or agent.content_types or {}
                    # Legacy categories: meme/educational/news/community/text
                    cat = pick_content_category(mix if isinstance(mix, dict) else {})
                    # Auto-upgrade: educational/news/community can pick quote/carousel or just text.
                    if cat in ["educational", "news", "community"]:
                        # If agent provided weights for LLM types, respect them.
                        w_text = float(mix.get("text_post") or 0.55) if isinstance(mix, dict) else 0.55
                        w_quote = float(mix.get("quote_image") or 0.2) if isinstance(mix, dict) else 0.2
                        w_car = float(mix.get("carousel_post") or 0.25) if isinstance(mix, dict) else 0.25
                        r = random.random() * max(w_text + w_quote + w_car, 1e-6)
                        if r < w_text:
                            llm_type = "text_post"
                        elif r < w_text + w_quote:
                            llm_type = "quote_image"
                        else:
                            llm_type = "carousel_post"
                    elif cat == "meme":
                        llm_type = "meme_post"
                    elif cat == "story":
                        llm_type = "story_image"
                    else:
                        llm_type = "text_post"

                    topic_id = int(used_topic_ids[0]) if used_topic_ids else 0

                    req = ContentRequest(
                        agent_id=agent.id,
                        platform="facebook",
                        content_type=llm_type,  # type: ignore[arg-type]
                        spec=ViralPostSpec(
                            topic=f"[{cat}] {topic}",
                            tone=[x for x in [agent.tone or "engaging", agent.writing_style or "", "short"] if x],
                            include_question=(cat == "community"),
                        ),
                        max_chars=240 if cat == "story" else 600,
                    )
                    try:
                        res = engine.generate(agent=agent, req=req)
                        out = res.output or {}
                    except Exception:
                        generation_errors += 1
                        # Unclaim topic so it can be retried later.
                        try:
                            from backend.topics.service import release_topics

                            release_topics(db=db, topic_ids=used_topic_ids_claimed or used_topic_ids, status="new")
                        except Exception:
                            pass
                        continue

                    media_url = None
                    media_urls = []

                    if llm_type == "story_image":
                        # Stories are image-first; we render a vertical snapshot using the draft text.
                        story_text = str(out.get("story_text") or "").strip()
                        if not story_text:
                            story_text = str(out.get("body") or out.get("caption") or "").strip()
                        if not story_text:
                            story_text = str(topic).strip()

                        # Avoid hashtags spam in story snapshots.
                        story_text = story_text.split("\n\n#")[0].strip()

                        try:
                            raw = (agent.name or "agent").strip().lower()
                            handle = "".join([c for c in raw if c.isalnum() or c == "_"])[:15] or "agent"
                            asset = media_engine.generate(
                                MediaGenerateRequest(
                                    agent_id=agent.id,
                                    kind="twitter_style",
                                    text=story_text,
                                    template=str(getattr(agent, "story_template", "twitter_dark") or "twitter_dark"),
                                    display_name=agent.name,
                                    handle=f"@{handle}",
                                    verified=True,
                                    provider="render",
                                    size="1080x1920",
                                    return_b64=False,
                                )
                            )
                            media_url = asset.url
                        except Exception:
                            media_url = None

                        # Store minimal content for audit logs; story publishing uses media_url.
                        content = story_text

                    elif llm_type == "meme_post": 
                        caption = str(out.get("caption") or "").strip() 
                        content = caption 
     
                        try: 
                            asset = media_engine.generate( 
                                MediaGenerateRequest( 
                                    agent_id=agent.id,
                                    kind="meme",
                                    top_text=str(out.get("top_text") or "").strip() or None,
                                    bottom_text=str(out.get("bottom_text") or "").strip() or None,
                                    image_prompt=str(out.get("image_prompt") or "").strip() or None,
                                    text=caption or topic,
                                    provider="render",
                                    size="1024x1024",
                                    return_b64=False,
                                )
                            )
                            media_url = asset.url
                        except Exception:
                            media_url = None
                    elif llm_type == "quote_image": 
                        caption = str(out.get("caption") or "").strip() 
                        content = caption 
                        try: 
                            asset = media_engine.generate( 
                                MediaGenerateRequest( 
                                    agent_id=agent.id,
                                    kind="quote_image",
                                    text=str(out.get("quote") or "").strip() or topic,
                                    attribution=str(out.get("attribution") or "").strip() or None,
                                    image_prompt=str(out.get("image_prompt") or "").strip() or None,
                                    provider="render",
                                    size="1024x1024",
                                    return_b64=False,
                                )
                            )
                            media_url = asset.url
                        except Exception:
                            media_url = None
                    elif llm_type == "carousel_post": 
                        caption = str(out.get("caption") or "").strip() 
                        content = caption
                        slides = out.get("slides") or []
                        try:
                            if not isinstance(slides, list) or not 2 <= len(slides) <= 10:
                                raise ValueError("Carousel requires 2 to 10 slides")
                            for slide in slides:
                                asset = media_engine.generate(MediaGenerateRequest(
                                    agent_id=agent.id, kind="carousel_slide", title=str(out.get("title") or "Carousel"),
                                    text=str(slide).strip(), provider="render", size="1024x1024", return_b64=False,
                                ))
                                if not asset.url:
                                    raise ValueError("Carousel image was not stored")
                                media_urls.append(asset.url)
                            media_url = media_urls[0]
                        except Exception:
                            generation_errors += 1
                            from backend.topics.service import release_topics
                            release_topics(db=db, topic_ids=used_topic_ids_claimed, status="new")
                            continue
                    else: 
                        hook = str(out.get("hook") or "").strip() 
                        insight = str(out.get("insight") or "").strip() 
                        body = str(out.get("body") or "").strip() 
                        cta = str(out.get("call_to_action") or "").strip() 
                        try:
                            from backend.content_engine.postprocess import collapse_redundant_segments

                            hook, insight, body, cta = collapse_redundant_segments(hook=hook, insight=insight, body=body, cta=cta)
                        except Exception:
                            pass

                        content = "\n\n".join([x for x in [hook, insight, body, cta] if x]) 
     
                    if llm_type in {"story_image", "meme_post", "quote_image", "carousel_post"} and not media_url:
                        generation_errors += 1
                        continue

                    # Occasional LLM hiccup: repeated paragraphs / duplicated blocks.
                    try:
                        from backend.content_engine.postprocess import dedupe_repeated_text

                        content = dedupe_repeated_text(content)
                    except Exception:
                        pass
     
                    # Apply per-agent hashtag rules (permanent + sampled from bank). 
                    # Stories are image-first; keep their stored text clean (no hashtag spam). 
                    if llm_type != "story_image": 
                        try: 
                            from backend.content_engine.hashtags import apply_hashtag_strategy

                            content = apply_hashtag_strategy(
                                content=content,
                                suggested_hashtags=(out.get("hashtags") or []) if isinstance(out, dict) else [],
                                permanent_hashtags=agent.permanent_hashtags or [],
                                hashtag_bank=agent.hashtag_bank or [],
                                hashtags_per_post=agent.hashtags_per_post,
                                hashtags_strategy=agent.hashtags_strategy,
                                topic=topic,
                            )
                        except Exception:
                            pass

                    if not str(content or "").strip():
                        generation_errors += 1
                        # Unclaim topic so it can be retried later.
                        try:
                            from backend.topics.service import release_topics

                            release_topics(db=db, topic_ids=used_topic_ids_claimed or used_topic_ids, status="new")
                        except Exception:
                            pass
                        continue

                    # Guardrails: block scheduling if content violates rules.
                    issues = validate_post(text=content, guardrails=agent.guardrails or {})
                    if issues:
                        blocked_guardrails += 1
                        # Unclaim topic so it can be retried with a different draft.
                        try:
                            from backend.topics.service import release_topics

                            release_topics(db=db, topic_ids=used_topic_ids_claimed or used_topic_ids, status="new")
                        except Exception:
                            pass
                        continue

                    # Product rule: feed text posts stay text-only. Image templates are for quote/image posts
                    # and story snapshots only (see story_image flow above).

                    approved = not bool((agent.guardrails or {}).get("preview_mode", True))
                    finalized = db.query(Post).filter(
                        Post.id == reservation_id, Post.post_status == "generating",
                        Post.generation_key == generation_key, Post.publish_started_at == lease_started,
                    ).update({
                        Post.content: content, Post.media_url: media_url,
                        Post.media_urls: media_urls, Post.content_type: llm_type,
                        Post.post_status: "scheduled", Post.publish_started_at: None,
                        Post.approved: approved,
                        Post.approved_at: datetime.now(timezone.utc) if approved else None,
                    }, synchronize_session=False)
                    db.commit()
                    if not finalized:
                        # A newer tick expired this lease while generation ran.
                        # Do not overwrite the replacement or reuse its topics.
                        continue
                    completed = True
                    db.expire(reserved)
                    post = db.get(Post, reservation_id)

                    # Lightweight activity log for visibility in the dashboard.
                    try:
                        from backend.models.agent_action_log import AgentActionLog

                        db.add(AgentActionLog(agent_id=agent.id, action_type="schedule_post", target_id=str(post.id)))
                        db.commit()
                    except Exception:
                        db.rollback()
                        logger.warning("Could not log generation for post %s", reservation_id)

                    # Mark the claimed topic as used after a post is created.
                    try:
                        from backend.topics.service import mark_topics_used

                        # Mark all used ids (claimed + reused) as "used"; idempotent and refreshes cache used_at.
                        mark_topics_used(db=db, topic_ids=used_topic_ids)
                    except Exception:
                        db.rollback()
                        logger.warning("Could not mark topics used for post %s", reservation_id)
                    created_total += 1
                    needed -= 1
                    completed = True
                except Exception:
                    generation_errors += 1
                    logger.exception("Generation failed for agent %s slot %s", agent.id, slot)
                finally:
                    if not completed:
                        db.rollback()
                        db.query(Post).filter(
                            Post.id == reservation_id, Post.post_status == "generating",
                            Post.generation_key == generation_key, Post.publish_started_at == lease_started,
                        ).update({Post.post_status: "failed", Post.generation_key: None, Post.content: "", Post.error_message: "Content generation did not complete"}, synchronize_session=False)
                        db.commit()
                        if used_topic_ids_claimed:
                            from backend.topics.service import release_topics
                            release_topics(db=db, topic_ids=used_topic_ids_claimed, status="new")

        return {
            "created": created_total,
            "skipped_no_topics": skipped_no_topics,
            "blocked_guardrails": blocked_guardrails,
            "generation_errors": generation_errors,
        }
    finally:
        db.close()


def publish_due_scheduled_posts(*, user_id: int | None = None) -> dict:
    from backend.publishing import dispatch_due_posts
    return dispatch_due_posts(user_id=user_id)


@celery_app.task(name="comment_intelligence.tick")
def comment_intelligence_tick() -> dict:
    """
    Module 6 comment intelligence tick:
    fetch comments -> classify -> generate reply -> publish reply.
    """
    db: Session = SessionLocal()
    try:
        agents = db.query(Agent).filter(Agent.status == "active").all()
        results = []
        for agent in agents:
            try:
                r = run_comment_pipeline_for_agent(agent_id=agent.id, max_posts=5)
            except Exception:
                logger.exception("Comment processing failed for agent %s", agent.id)
                continue
            results.append(
                {
                    "agent_id": agent.id,
                    "fetched": r.fetched,
                    "classified": r.classified,
                    "replied": r.replied,
                    "skipped_spam": r.skipped_spam,
                }
            )
        return {"ok": True, "results": results}
    finally:
        db.close()


@celery_app.task(name="comment_monitor_worker.tick")
def comment_monitor_worker_tick() -> dict:
    """
    Alias for comment intelligence tick (monitor + reply pipeline).
    """
    return comment_intelligence_tick()


@celery_app.task(name="engagement.tick")
def engagement_tick(user_id: int | None = None) -> dict:
    """
    Module 7 engagement tick:
    autolike posts/comments, pin top comments (internal).
    """
    r = run_engagement_tick(user_id=user_id)
    return {
        "ok": True,
        "agents_processed": r.agents_processed,
        "posts_liked": r.posts_liked,
        "comments_liked": r.comments_liked,
        "comments_pinned": r.comments_pinned,
    }


@celery_app.task(name="analytics.tick")
def analytics_tick(user_id: int | None = None) -> dict:
    """
    Module 8 analytics collector:
    - followers growth (page fan_count time series)
    - post reach (impressions)
    - engagement rate + points
    """
    r = run_collector(user_id=user_id)
    return {
        "ok": True,
        "pages_sampled": r.pages_sampled,
        "posts_sampled": r.posts_sampled,
        "analytics_rows_written": r.analytics_rows_written,
    }


@celery_app.task(name="analytics_collector_worker.tick")
def analytics_collector_worker_tick() -> dict:
    """
    Alias for analytics tick.
    """
    return analytics_tick()


@celery_app.task(name="agent_engine.tick_all")
def agent_engine_tick_all() -> dict:
    """
    Run the agent workflow loop for all active agents (every 6 hours).
    """
    db: Session = SessionLocal()
    try:
        agent_ids = [a.id for a in db.query(Agent).filter(Agent.status == "active").order_by(Agent.id).all()]
    finally:
        db.close()
    if not agent_ids:
        return {"ok": True, "agent_count": 0}
    g = group(run_agent_cycle.s(aid) for aid in agent_ids)
    res = g.apply_async()
    return {"ok": True, "agent_count": len(agent_ids), "group_id": res.id}


@celery_app.task(name="comment_intelligence.run_for_agent")
def comment_intelligence_run_for_agent(agent_id: int) -> dict:
    try:
        from backend.dev.heartbeat import mark_start, mark_finish

        mark_start("comment_intelligence.run_for_agent", meta={"agent_id": int(agent_id)})
    except Exception:
        mark_start = None  # type: ignore[assignment]
        mark_finish = None  # type: ignore[assignment]

    try:
        r = run_comment_pipeline_for_agent(agent_id=agent_id, max_posts=10)
        out = {"ok": True, "agent_id": agent_id, "fetched": r.fetched, "classified": r.classified, "replied": r.replied, "skipped_spam": r.skipped_spam}
        try:
            if mark_finish:
                mark_finish("comment_intelligence.run_for_agent", ok=True, meta=out)
        except Exception:
            pass
        return out
    except Exception as e:
        try:
            if mark_finish:
                mark_finish("comment_intelligence.run_for_agent", ok=False, error=str(e), meta={"agent_id": int(agent_id)})
        except Exception:
            pass
        raise


@celery_app.task(name="engagement.run_for_agent")
def engagement_run_for_agent(agent_id: int) -> dict:
    r = run_engagement_tick(agent_id=agent_id, max_agents=1, max_posts_per_agent=3)
    return {"ok": True, "agent_id": agent_id, "posts_liked": r.posts_liked, "comments_liked": r.comments_liked, "comments_pinned": r.comments_pinned}


@celery_app.task(name="orchestrator.tick")
def orchestrator_tick(user_id: int | None = None) -> dict:
    """
    Module 9 Multi-Agent Orchestrator:
    fan-out per-agent loops so multiple agents can run concurrently.
    """
    db: Session = SessionLocal()
    try:
        agents_q = db.query(Agent).filter(Agent.status == "active")
        if user_id is not None:
            agents_q = agents_q.filter(Agent.user_id == user_id)
        agent_ids = [a.id for a in agents_q.order_by(Agent.id).all()]
    finally:
        db.close()

    jobs = []

    # Scheduler is global (creates posts and enqueues due ones).
    jobs.append(scheduler_tick.s(user_id=user_id))

    # Agent loops and comment management per agent.
    if agent_ids:
        jobs.append(group(run_agent_cycle.s(aid) for aid in agent_ids))
        jobs.append(group(engagement_run_for_agent.s(aid) for aid in agent_ids))

    # Analytics is global.
    jobs.append(analytics_tick.s(user_id=user_id))

    try:
        from backend.dev.heartbeat import mark_start, mark_finish

        mark_start("orchestrator.tick", meta={"agent_count": len(agent_ids)})
    except Exception:
        mark_start = None  # type: ignore[assignment]
        mark_finish = None  # type: ignore[assignment]

    try:
        async_result = group(jobs).apply_async()
        out = {"ok": True, "agent_count": len(agent_ids), "group_id": async_result.id}
        try:
            if mark_finish:
                mark_finish("orchestrator.tick", ok=True, meta=out)
        except Exception:
            pass
        return out
    except Exception as e:
        try:
            if mark_finish:
                mark_finish("orchestrator.tick", ok=False, error=str(e), meta={"agent_count": len(agent_ids)})
        except Exception:
            pass
        raise


@celery_app.task(name="post_scheduler_worker.publish_post")
def publish_post(post_id: int) -> dict:
    from backend.publishing import publish_prepared_post
    return publish_prepared_post(post_id)
