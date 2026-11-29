from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.agent import AgentCreateRequest, AgentResponse, AgentUpdateRequest
from backend.api.schemas.activity import AgentActivityItem
from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.agent_action_log import AgentActionLog
from backend.models.page import Page
from backend.workers.tasks import run_agent_cycle
from config.settings import settings

router = APIRouter()


@router.post("", response_model=AgentResponse)
def create_agent(payload: AgentCreateRequest, db: Session = Depends(get_db)) -> AgentResponse:
    page = db.get(Page, payload.page_id)
    if not page or page.platform != 'facebook':
        raise HTTPException(status_code=400, detail="Choose a connected Facebook Page")
    if page.user_id != payload.user_id:
        raise HTTPException(status_code=403, detail="Page does not belong to user")
    schedule = dict(payload.posting_schedule)
    if 'timezone' not in schedule:
        schedule['timezone_mode'] = 'account'

    agent = Agent(
        user_id=payload.user_id,
        page_id=payload.page_id,
        name=payload.name,
        description=payload.description,
        personality=payload.personality,
        tone=payload.tone,
        writing_style=payload.writing_style,
        instructions=getattr(payload, "instructions", "") or "",
        posting_frequency=payload.posting_frequency,
        content_mix=payload.content_mix or payload.content_types,
        content_types=payload.content_types,
        posting_schedule=schedule,
        hashtags_strategy=payload.hashtags_strategy,
        permanent_hashtags=payload.permanent_hashtags,
        hashtag_bank=payload.hashtag_bank,
        hashtags_per_post=payload.hashtags_per_post,
        engagement_style=payload.engagement_style,
        auto_reply_enabled=payload.auto_reply_enabled,
        max_replies_per_hour=payload.max_replies_per_hour,
        autolike_enabled=payload.autolike_enabled,
        like_comments_enabled=payload.like_comments_enabled,
        max_likes_per_hour=payload.max_likes_per_hour,
        pin_enabled=payload.pin_enabled,
        pin_min_like_count=payload.pin_min_like_count,
        pin_top_n=payload.pin_top_n,
        guardrails={"preview_mode": False, **payload.guardrails},
        template_mix=payload.template_mix,
        quote_template_mix=getattr(payload, "quote_template_mix", None) or {},
        story_enabled=bool(getattr(payload, "story_enabled", False)),
        story_share_all_posts=bool(getattr(payload, "story_share_all_posts", False)),
        story_delay_seconds=int(payload.story_delay_seconds if getattr(payload, "story_delay_seconds", None) is not None else 20),
        story_template=str(getattr(payload, "story_template", "twitter_dark") or "twitter_dark"),
        recent_headlines_days=int(getattr(payload, "recent_headlines_days", 10) or 10),
        status="paused",
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return AgentResponse(
        id=agent.id,
        user_id=agent.user_id,
        page_id=agent.page_id,
        name=agent.name,
        description=agent.description,
        personality=agent.personality,
        tone=agent.tone,
        writing_style=agent.writing_style,
        instructions=getattr(agent, "instructions", "") or "",
        posting_frequency=agent.posting_frequency,
        content_mix=agent.content_mix,
        posting_schedule=agent.posting_schedule,
        hashtags_strategy=agent.hashtags_strategy,
        permanent_hashtags=[str(x) for x in (agent.permanent_hashtags or []) if str(x).strip()],
        hashtag_bank=[str(x) for x in (agent.hashtag_bank or []) if str(x).strip()],
        hashtags_per_post=int(agent.hashtags_per_post or 0),
        engagement_style=agent.engagement_style,
        auto_reply_enabled=bool(agent.auto_reply_enabled),
        max_replies_per_hour=int(agent.max_replies_per_hour),
        autolike_enabled=bool(agent.autolike_enabled),
        like_comments_enabled=bool(agent.like_comments_enabled),
        max_likes_per_hour=int(agent.max_likes_per_hour),
        pin_enabled=bool(agent.pin_enabled),
        pin_min_like_count=int(agent.pin_min_like_count),
        pin_top_n=int(agent.pin_top_n),
        guardrails=agent.guardrails or {},
        template_mix=agent.template_mix or {},
        quote_template_mix=getattr(agent, "quote_template_mix", None) or {},
        story_enabled=bool(getattr(agent, "story_enabled", False)),
        story_share_all_posts=bool(getattr(agent, "story_share_all_posts", False)),
        story_delay_seconds=int(getattr(agent, "story_delay_seconds", 20) if getattr(agent, "story_delay_seconds", None) is not None else 20),
        story_template=str(getattr(agent, "story_template", "twitter_dark") or "twitter_dark"),
        recent_headlines_days=int(getattr(agent, "recent_headlines_days", 10) or 10),
        content_types=agent.content_types,
        status=agent.status,
    )


@router.get("", response_model=list[AgentResponse])
def list_agents(user_id: int, db: Session = Depends(get_db)) -> list[AgentResponse]:
    agents = db.query(Agent).filter(Agent.user_id == user_id).all()
    return [
        AgentResponse(
            id=a.id,
            user_id=a.user_id,
            page_id=a.page_id,
            name=a.name,
            description=a.description,
            personality=a.personality,
            tone=a.tone,
            writing_style=a.writing_style,
            instructions=getattr(a, "instructions", "") or "",
            posting_frequency=a.posting_frequency,
            content_mix=a.content_mix,
            posting_schedule=a.posting_schedule,
            hashtags_strategy=a.hashtags_strategy,
            permanent_hashtags=[str(x) for x in (a.permanent_hashtags or []) if str(x).strip()],
            hashtag_bank=[str(x) for x in (a.hashtag_bank or []) if str(x).strip()],
            hashtags_per_post=int(a.hashtags_per_post or 0),
            engagement_style=a.engagement_style,
            auto_reply_enabled=bool(a.auto_reply_enabled),
            max_replies_per_hour=int(a.max_replies_per_hour),
            autolike_enabled=bool(a.autolike_enabled),
            like_comments_enabled=bool(a.like_comments_enabled),
            max_likes_per_hour=int(a.max_likes_per_hour),
            pin_enabled=bool(a.pin_enabled),
            pin_min_like_count=int(a.pin_min_like_count),
            pin_top_n=int(a.pin_top_n),
            guardrails=a.guardrails or {},
            template_mix=a.template_mix or {},
            quote_template_mix=getattr(a, "quote_template_mix", None) or {},
            story_enabled=bool(getattr(a, "story_enabled", False)),
            story_share_all_posts=bool(getattr(a, "story_share_all_posts", False)),
            story_delay_seconds=int(getattr(a, "story_delay_seconds", 20) if getattr(a, "story_delay_seconds", None) is not None else 20),
            story_template=str(getattr(a, "story_template", "twitter_dark") or "twitter_dark"),
            recent_headlines_days=int(getattr(a, "recent_headlines_days", 10) or 10),
            content_types=a.content_types,
            status=a.status,
        )
        for a in agents
    ]


@router.get("/{agent_id}/activity", response_model=list[AgentActivityItem])
def agent_activity(agent_id: int, limit: int = 50, db: Session = Depends(get_db)) -> list[AgentActivityItem]:
    rows = (
        db.query(AgentActionLog)
        .filter(AgentActionLog.agent_id == agent_id)
        .order_by(AgentActionLog.id.desc())
        .limit(min(int(limit or 50), 200))
        .all()
    )
    return [
        AgentActivityItem(
            id=r.id,
            agent_id=r.agent_id,
            action_type=r.action_type,
            target_id=r.target_id,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.patch("/{agent_id}", response_model=AgentResponse)
def update_agent(agent_id: int, payload: AgentUpdateRequest, db: Session = Depends(get_db)) -> AgentResponse:
    agent = db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if payload.status == "active":
        from backend.models.user import User
        owner = db.get(User, agent.user_id)
        page = db.get(Page, agent.page_id)
        if not owner or owner.daily_text_limit <= 0 or not page or page.platform != 'facebook' or page.credential_issue_at:
            raise HTTPException(400, "Complete Page connection and daily generation limits before starting")
        if not any((settings.openai_api_key, settings.anthropic_api_key, settings.gemini_api_key)):
            raise HTTPException(409, 'Configure a text generation provider before starting the agent')
    data = payload.model_dump(exclude_unset=True)
    if 'posting_schedule' in data and 'timezone' not in data['posting_schedule']:
        data['posting_schedule']['timezone_mode'] = 'account'
    for k, v in data.items():
        setattr(agent, k, v)

    db.commit()
    db.refresh(agent)
    return AgentResponse(
        id=agent.id,
        user_id=agent.user_id,
        page_id=agent.page_id,
        name=agent.name,
        description=agent.description,
        personality=agent.personality,
        tone=agent.tone,
        writing_style=agent.writing_style,
        instructions=getattr(agent, "instructions", "") or "",
        posting_frequency=agent.posting_frequency,
        content_mix=agent.content_mix,
        posting_schedule=agent.posting_schedule,
        hashtags_strategy=agent.hashtags_strategy,
        permanent_hashtags=[str(x) for x in (agent.permanent_hashtags or []) if str(x).strip()],
        hashtag_bank=[str(x) for x in (agent.hashtag_bank or []) if str(x).strip()],
        hashtags_per_post=int(agent.hashtags_per_post or 0),
        engagement_style=agent.engagement_style,
        auto_reply_enabled=bool(agent.auto_reply_enabled),
        max_replies_per_hour=int(agent.max_replies_per_hour),
        autolike_enabled=bool(agent.autolike_enabled),
        like_comments_enabled=bool(agent.like_comments_enabled),
        max_likes_per_hour=int(agent.max_likes_per_hour),
        pin_enabled=bool(agent.pin_enabled),
        pin_min_like_count=int(agent.pin_min_like_count),
        pin_top_n=int(agent.pin_top_n),
        guardrails=agent.guardrails or {},
        template_mix=agent.template_mix or {},
        quote_template_mix=getattr(agent, "quote_template_mix", None) or {},
        story_enabled=bool(getattr(agent, "story_enabled", False)),
        story_share_all_posts=bool(getattr(agent, "story_share_all_posts", False)),
        story_delay_seconds=int(getattr(agent, "story_delay_seconds", 20) if getattr(agent, "story_delay_seconds", None) is not None else 20),
        story_template=str(getattr(agent, "story_template", "twitter_dark") or "twitter_dark"),
        recent_headlines_days=int(getattr(agent, "recent_headlines_days", 10) or 10),
        content_types=agent.content_types,
        status=agent.status,
    )


@router.post("/{agent_id}/run-cycle")
def run_cycle(agent_id: int, db: Session = Depends(get_db)) -> dict:
    """
    Trigger a single agent workflow loop iteration (Celery background job).
    """
    if not db.get(Agent, agent_id):
        raise HTTPException(status_code=404, detail="Agent not found")
    in_memory_broker = str(settings.redis_url or "").lower().startswith("memory://")
    if settings.celery_always_eager or in_memory_broker:
        # No broker required: run inline for dev ergonomics.
        res = run_agent_cycle.apply(args=[agent_id])
        return {"ok": True, "eager": True, "result": res.get()}

    job = run_agent_cycle.delay(agent_id)
    return {"ok": True, "eager": False, "job_id": job.id}
