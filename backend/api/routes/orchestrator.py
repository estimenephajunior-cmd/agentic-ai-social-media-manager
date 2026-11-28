from __future__ import annotations

from backend.security.auth import require_user, require_admin
from fastapi import Request, APIRouter

from backend.workers.tasks import orchestrator_tick
from backend.dev.heartbeat import snapshot

router = APIRouter()


@router.post("/tick")
def tick(request: Request) -> dict:
    job = orchestrator_tick.delay(user_id=require_user(request).id)
    return {"ok": True, "job_id": job.id}


@router.get("/status")
def status(request: Request) -> dict:
    """
    Local-dev visibility endpoint.

    Shows last start/finish/ok/error for orchestrator + scheduler + comment pipeline,
    as recorded in-process.
    """
    require_admin(request)
    return {"ok": True, "heartbeats": snapshot()}
