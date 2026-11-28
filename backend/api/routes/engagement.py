from __future__ import annotations

from datetime import datetime, timezone, timedelta

from backend.security.auth import require_user
from fastapi import Request, APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.workers.tasks import engagement_tick
from backend.api.schemas.engagement_task import (
    EngagementSuggestTextRequest,
    EngagementTaskApproveRequest,
    EngagementTaskCompleteRequest,
    EngagementTaskCreateRequest,
    EngagementTaskResponse,
    EngagementBulkScheduleRequest,
)
from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.models import ContentRequest, ViralPostSpec
from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.engagement_task import EngagementTask

router = APIRouter()


def _to_resp(t: EngagementTask) -> EngagementTaskResponse:
    return EngagementTaskResponse(
        id=t.id,
        user_id=t.user_id,
        agent_id=t.agent_id,
        platform=t.platform,
        action_type=t.action_type,
        target_url=t.target_url,
        target_label=t.target_label,
        status=t.status,
        suggested_text=t.suggested_text,
        approved_text=t.approved_text,
        scheduled_at=t.scheduled_at,
        approved_at=t.approved_at,
        completed_at=t.completed_at,
        created_at=t.created_at,
    )


@router.post("/tick")
def tick(request: Request) -> dict:
    job = engagement_tick.delay(user_id=require_user(request).id)
    return {"ok": True, "job_id": job.id}


@router.post("/tasks", response_model=EngagementTaskResponse)
def create_task(payload: EngagementTaskCreateRequest, db: Session = Depends(get_db)) -> EngagementTaskResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Invalid agent_id")
    if agent.user_id != payload.user_id:
        raise HTTPException(status_code=403, detail="Agent does not belong to user")

    t = EngagementTask(
        user_id=payload.user_id,
        agent_id=payload.agent_id,
        platform=payload.platform,
        action_type=payload.action_type,
        target_url=payload.target_url,
        target_label=payload.target_label,
        status="proposed",
        scheduled_at=payload.scheduled_at,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return _to_resp(t)


@router.post("/tasks/bulk-schedule")
def bulk_schedule(payload: EngagementBulkScheduleRequest, db: Session = Depends(get_db)) -> dict:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Invalid agent_id")
    if agent.user_id != payload.user_id:
        raise HTTPException(status_code=403, detail="Agent does not belong to user")

    urls = [u.strip() for u in (payload.target_urls or []) if u and u.strip()]
    if not urls:
        raise HTTPException(status_code=400, detail="target_urls is empty")

    start = payload.start_at or datetime.now(timezone.utc)
    interval = int(payload.interval_minutes or 60)

    created = 0
    for i, u in enumerate(urls[:500]):
        t = EngagementTask(
            user_id=payload.user_id,
            agent_id=payload.agent_id,
            platform=payload.platform,
            action_type=payload.action_type,
            target_url=u,
            status="approved",  # scheduling implies user intent to execute
            scheduled_at=start + timedelta(minutes=i * interval),
        )
        t.approved_at = datetime.now(timezone.utc)
        db.add(t)
        created += 1

    db.commit()
    return {"ok": True, "created": created, "start_at": start.isoformat(), "interval_minutes": interval}


@router.get("/tasks", response_model=list[EngagementTaskResponse])
def list_tasks(
    user_id: int,
    agent_id: int | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
) -> list[EngagementTaskResponse]:
    q = db.query(EngagementTask).filter(EngagementTask.user_id == user_id)
    if agent_id is not None:
        q = q.filter(EngagementTask.agent_id == agent_id)
    if status:
        q = q.filter(EngagementTask.status == status)
    rows = q.order_by(EngagementTask.id.desc()).limit(200).all()
    return [_to_resp(r) for r in rows]


@router.get("/tasks/next-due", response_model=EngagementTaskResponse | None)
def next_due_task(
    user_id: int,
    agent_id: int | None = None,
    db: Session = Depends(get_db),
) -> EngagementTaskResponse | None:
    """
    Returns the next approved task that is due now (scheduled_at <= now), for a lightweight "what do I do next" UX.
    """
    now = datetime.now(timezone.utc)
    q = (
        db.query(EngagementTask)
        .filter(EngagementTask.user_id == user_id)
        .filter(EngagementTask.status == "approved")
        .filter(EngagementTask.scheduled_at.isnot(None))
        .filter(EngagementTask.scheduled_at <= now)
    )
    if agent_id is not None:
        q = q.filter(EngagementTask.agent_id == agent_id)
    t = q.order_by(EngagementTask.scheduled_at.asc(), EngagementTask.id.asc()).first()
    return _to_resp(t) if t else None


@router.post("/tasks/{task_id}/suggest-text", response_model=EngagementTaskResponse)
def suggest_text(task_id: int, payload: EngagementSuggestTextRequest, db: Session = Depends(get_db)) -> EngagementTaskResponse:
    t = db.get(EngagementTask, task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")

    if t.suggested_text and not payload.regenerate:
        return EngagementTaskResponse(**t.__dict__)

    agent = db.get(Agent, t.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Agent not found")

    engine = ContentGenerationEngine()
    spec = ViralPostSpec(
        topic=(
            f"Engagement task: {t.action_type}\n"
            f"Target: {t.target_label or t.target_url}\n"
            "Write a natural, non-spammy short comment that adds value."
        ),
        tone=[x for x in [agent.tone or "engaging", agent.writing_style or "", "short"] if x],
        include_question=(t.action_type == "comment"),
    )
    req = ContentRequest(
        agent_id=agent.id,
        platform=t.platform,
        content_type="outreach_comment",
        spec=spec,
        max_chars=280,
    )
    res = engine.generate(agent=agent, req=req)
    out = res.output or {}
    text = str(out.get("comment") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Failed to generate text")

    t.suggested_text = text
    db.commit()
    db.refresh(t)
    return _to_resp(t)


@router.post("/tasks/{task_id}/approve", response_model=EngagementTaskResponse)
def approve_task(task_id: int, payload: EngagementTaskApproveRequest, db: Session = Depends(get_db)) -> EngagementTaskResponse:
    t = db.get(EngagementTask, task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")

    t.status = "approved"
    t.approved_at = datetime.now(timezone.utc)
    if payload.approved_text is not None:
        t.approved_text = payload.approved_text.strip() or None
    if payload.scheduled_at is not None:
        t.scheduled_at = payload.scheduled_at

    db.commit()
    db.refresh(t)
    return _to_resp(t)


@router.post("/tasks/{task_id}/complete", response_model=EngagementTaskResponse)
def complete_task(task_id: int, payload: EngagementTaskCompleteRequest, db: Session = Depends(get_db)) -> EngagementTaskResponse:
    t = db.get(EngagementTask, task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")

    st = (payload.status or "").strip().lower()
    if st not in {"done", "skipped"}:
        raise HTTPException(status_code=400, detail="status must be done or skipped")

    t.status = st
    t.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(t)
    return _to_resp(t)
