from __future__ import annotations

from datetime import datetime, timezone

from langgraph.graph import END, StateGraph
from sqlalchemy import desc

from backend.agents.types import AgentCycleState, AgentContext
from backend.db.session import SessionLocal
from backend.models.agent import Agent
from backend.models.page import Page
from backend.models.post import Post


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _append_error(state: AgentCycleState, msg: str) -> AgentCycleState:
    errors = list(state.get("errors", []))
    errors.append(msg)
    state["errors"] = errors
    return state


def load_context(state: AgentCycleState) -> AgentCycleState:
    agent_id = state["agent_id"]
    db = SessionLocal()
    try:
        agent = db.get(Agent, agent_id)
        if not agent:
            return _append_error(state, f"Agent {agent_id} not found")

        page = db.get(Page, agent.page_id)
        if not page:
            return _append_error(state, f"Page {agent.page_id} not found for agent {agent_id}")

        ctx: AgentContext = {
            "agent_id": agent.id,
            "page_internal_id": page.id,
            "platform": page.platform,
            "platform_page_id": page.page_id,
            "name": agent.name,
            "description": agent.description,
            "personality": agent.personality,
            "tone": agent.tone,
            "writing_style": agent.writing_style,
            "posting_frequency": agent.posting_frequency,
            "content_mix": agent.content_mix or agent.content_types or {},
            "hashtags_strategy": agent.hashtags_strategy,
            "engagement_style": agent.engagement_style,
        }
        state["context"] = ctx
        state["now_iso"] = _utcnow().isoformat()
        return state
    finally:
        db.close()


def choose_action(state: AgentCycleState) -> str:
    """
    Router: decide whether to generate/publish in this cycle.
    """
    if state.get("errors"):
        return "monitor_and_analyze"

    ctx = state["context"]
    db = SessionLocal()
    try:
        agent = db.get(Agent, ctx["agent_id"])
        preview_mode = True
        try:
            preview_mode = bool((agent.guardrails or {}).get("preview_mode", True)) if agent else True
        except Exception:
            preview_mode = True

        if preview_mode:
            # If we're running approval-first, prefer to *not* generate during the agent cycle
            # when there are already upcoming scheduled posts (the Scheduler job owns the queue).
            upcoming = (
                db.query(Post)
                .filter(Post.agent_id == ctx["agent_id"])
                .filter(Post.post_status.in_(["scheduled", "queued"]))
                .filter(Post.scheduled_time.isnot(None))
                .filter(Post.scheduled_time > _utcnow())
                .count()
            )
            if upcoming >= 1:
                return "monitor_and_analyze"

        # Simple pacing: posts_per_day => minimum spacing.
        posts_per_day = max(int(ctx["posting_frequency"]), 1)
        min_spacing_seconds = int((24 * 3600) / posts_per_day)

        last = (
            db.query(Post)
            .filter(Post.agent_id == ctx["agent_id"])
            .filter(Post.post_status == "published")
            .order_by(desc(Post.published_time))
            .first()
        )
        if not last or not last.published_time:
            return "generate"

        published_time = last.published_time
        if published_time.tzinfo is None:
            published_time = published_time.replace(tzinfo=timezone.utc)
        elapsed = (_utcnow() - published_time).total_seconds()
        if elapsed >= min_spacing_seconds:
            return "generate"
        return "monitor_and_analyze"
    finally:
        db.close()


def generate_content(state: AgentCycleState) -> AgentCycleState:
    """The scheduler owns generation for every entry point, including agents."""
    try:
        from backend.workers.tasks import ensure_scheduled_queue
        state["generation"] = ensure_scheduled_queue(agent_id=state["agent_id"])
    except Exception as exc:
        return _append_error(state, f"Content generation failed: {exc}")
    return state


def publish_post(state: AgentCycleState) -> AgentCycleState:
    from backend.publishing import dispatch_due_posts
    db = SessionLocal()
    try:
        agent = db.get(Agent, state["agent_id"])
        state["dispatch"] = dispatch_due_posts(user_id=agent.user_id) if agent else {}
    finally:
        db.close()
    return state


def monitor_and_reply(state: AgentCycleState) -> AgentCycleState:
    """Use the same settings, rate limits and thread rules as the comment worker."""
    try:
        from backend.engagement.comment_intelligence.pipeline import run_comment_pipeline_for_agent
        result = run_comment_pipeline_for_agent(agent_id=state["agent_id"])
        state["replied_comments"] = result.replied
    except Exception as exc:
        return _append_error(state, f"Monitor/reply failed: {exc}")
    return state


def analyze_and_adjust(state: AgentCycleState) -> AgentCycleState:
    """Use collected performance, rather than metrics of a just-published post."""
    from sqlalchemy import func
    from datetime import timedelta
    from backend.models.agent_action_log import AgentActionLog

    category_for_type = {"text_post": "text", "text": "text", "meme_post": "meme", "quote_image": "educational", "carousel_post": "educational", "story_image": "story"}
    db = SessionLocal()
    try:
        agent = db.get(Agent, state["agent_id"])
        if not agent or agent.status != "active":
            return state
        rows = db.query(Post.content_type, func.count(Post.id), func.avg(Post.engagement_score)).filter(
            Post.agent_id == agent.id, Post.post_status == "published",
            Post.published_time >= _utcnow() - timedelta(days=30),
        ).group_by(Post.content_type).all()
        scores = {}
        counts = {}
        for content_type, count, score in rows:
            category = category_for_type.get(content_type)
            if category:
                counts[category] = counts.get(category, 0) + count
                scores[category] = scores.get(category, 0.0) + float(score or 0) * count
        mix = dict(agent.content_mix or {})
        eligible = {key: scores[key] / count for key, count in counts.items() if count >= 3 and float(mix.get(key, 0)) > 0}
        if len(eligible) < 2 or sum(eligible.values()) <= 0:
            return state
        db.query(Agent).filter(Agent.id == agent.id).update({Agent.posting_frequency: Agent.posting_frequency}, synchronize_session=False)
        today = _utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        if db.query(AgentActionLog.id).filter(AgentActionLog.agent_id == agent.id, AgentActionLog.action_type == "optimize_strategy", AgentActionLog.created_at >= today).first():
            return state
        # Fixed allocation from measured averages makes repeated runs stable.
        # Keep 20% exploration weight so a weaker category can still improve.
        total = sum(eligible.values())
        mix = dict(agent.content_mix or {})
        allocation = sum(float(mix.get(key, 0)) for key in eligible) or 100.0
        targets = {key: allocation * (0.2 / len(eligible) + 0.8 * score / total) for key, score in eligible.items()}
        deltas = {key: target - float(mix[key]) for key, target in targets.items()}
        largest = max(abs(delta) for delta in deltas.values())
        fraction = min(1.0, allocation * 0.1 / largest) if largest else 0.0
        for key, delta in deltas.items():
            mix[key] = float(mix[key]) + delta * fraction
        agent.content_mix = mix
        db.add(AgentActionLog(agent_id=agent.id, action_type="optimize_strategy", target_id=None))
        db.commit()
        state["adjustments"] = {"content_mix": mix}
    except Exception as exc:
        return _append_error(state, f"Analyze/adjust failed: {exc}")
    finally:
        db.close()
    return state


def build_agent_cycle_graph():
    g: StateGraph[AgentCycleState] = StateGraph(AgentCycleState)

    g.add_node("load_context", load_context)
    g.add_node("generate_content", generate_content)
    g.add_node("publish_post", publish_post)
    g.add_node("monitor_and_reply", monitor_and_reply)
    g.add_node("analyze_and_adjust", analyze_and_adjust)

    g.set_entry_point("load_context")

    g.add_conditional_edges(
        "load_context",
        choose_action,
        {
            "generate": "generate_content",
            "monitor_and_analyze": "monitor_and_reply",
        },
    )

    def _after_generate(state: AgentCycleState) -> str:
        if state.get("errors"):
            return "monitor"
        return "publish"

    g.add_conditional_edges(
        "generate_content",
        _after_generate,
        {
            "publish": "publish_post",
            "monitor": "monitor_and_reply",
        },
    )
    g.add_edge("publish_post", "monitor_and_reply")
    g.add_edge("monitor_and_reply", "analyze_and_adjust")
    g.add_edge("analyze_and_adjust", END)

    return g.compile()
