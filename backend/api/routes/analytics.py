from __future__ import annotations

from backend.security.auth import require_user
from fastapi import Request, APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.analytics.queries import (
    best_performing_content_type,
    engagement_rate_per_post,
    follower_growth_over_time,
    top_performing_posts,
)
from backend.db.session import get_db
from backend.workers.tasks import analytics_tick

router = APIRouter()


@router.post("/tick")
def tick(request: Request) -> dict:
    job = analytics_tick.delay(user_id=require_user(request).id)
    return {"ok": True, "job_id": job.id}


@router.get("/follower-growth")
def follower_growth(page_id: int, days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db)) -> dict:
    return {"page_id": page_id, "series": follower_growth_over_time(db=db, page_id=page_id, days=days),
            "followers_series": follower_growth_over_time(db=db, page_id=page_id, days=days, followers=True)}


@router.get("/engagement-rate")
def engagement_rate(agent_id: int | None = None, limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)) -> dict:
    return {"series": engagement_rate_per_post(db=db, agent_id=agent_id, limit=limit)}


@router.get("/top-posts")
def top_posts(agent_id: int | None = None, limit: int = Query(10, ge=1, le=200), db: Session = Depends(get_db)) -> dict:
    return {"posts": top_performing_posts(db=db, agent_id=agent_id, limit=limit)}


@router.get("/best-content-type")
def best_content_type(agent_id: int | None = None, days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db)) -> dict:
    return {"buckets": best_performing_content_type(db=db, agent_id=agent_id, days=days)}

