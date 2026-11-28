from __future__ import annotations

from datetime import datetime, timezone

from backend.security.auth import require_user
from fastapi import Request, APIRouter, Depends
from sqlalchemy.orm import Session

from backend.db.session import get_db
from backend.workers.tasks import scheduler_tick

router = APIRouter()


@router.post("/tick")
def tick(request: Request) -> dict:
    """
    Trigger a scheduler tick immediately (Celery background job).
    """
    job = scheduler_tick.delay(user_id=require_user(request).id)
    return {"ok": True, "job_id": job.id}

