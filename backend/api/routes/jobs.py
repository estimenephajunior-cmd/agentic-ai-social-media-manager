from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, defer

from backend.db.session import get_db
from backend.jobs import create_job, dispatch_job, serialize_job
from backend.models.operations import Job
from backend.security.auth import require_user

router = APIRouter()


class JobCreateRequest(BaseModel):
    kind: str = Field(min_length=1, max_length=48)
    payload: dict[str, Any]
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)


@router.post("", status_code=202)
def submit(payload: JobCreateRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    user = require_user(request)
    job = create_job(db, user, payload.kind, payload.payload, payload.idempotency_key)
    if job.status == "queued":
        dispatch_job(job.id)
        db.refresh(job)
    return serialize_job(job)


@router.get("")
def list_jobs(request: Request, limit: int = 50, offset: int = 0, db: Session = Depends(get_db)) -> dict:
    if not 1 <= limit <= 200 or not 0 <= offset <= 100000:
        raise HTTPException(422, "Invalid pagination")
    user = require_user(request)
    rows = db.query(Job).options(defer(Job.payload), defer(Job.result)).filter(Job.user_id == user.id).order_by(Job.created_at.desc(), Job.id.desc()).offset(offset).limit(limit).all()
    return {"items": [serialize_job(row, include_result=False) for row in rows], "offset": offset, "limit": limit}


@router.get("/{job_id}")
def get_job(job_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    user = require_user(request)
    job = db.query(Job).filter(Job.id == job_id, Job.user_id == user.id).one_or_none()
    if job is None:
        raise HTTPException(404, "Job not found")
    return serialize_job(job)


@router.post("/{job_id}/cancel")
def cancel(job_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    user = require_user(request)
    job = db.query(Job).filter(Job.id == job_id, Job.user_id == user.id).one_or_none()
    if job is None:
        raise HTTPException(404, "Job not found")
    if job.status == "canceled":
        return serialize_job(job)
    if job.status != "queued":
        raise HTTPException(409, "The provider request has already started or finished; it cannot be canceled")
    changed = db.query(Job).filter(Job.id == job_id, Job.user_id == user.id, Job.status == "queued").update(
        {Job.status: "canceled", Job.finished_at: datetime.now(timezone.utc)}, synchronize_session=False)
    if not changed:
        db.rollback()
        raise HTTPException(409, "The provider request started while canceling; refresh its status")
    db.commit()
    db.refresh(job)
    return serialize_job(job)
