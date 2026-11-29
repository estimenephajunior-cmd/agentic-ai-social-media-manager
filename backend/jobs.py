"""Durable, tenant-owned generation jobs.

The database is the outbox. Broker delivery may be repeated, but a compare-and-set
claim prevents a second provider request. A worker lost after claiming is failed
for manual inspection; paid requests are never automatically replayed.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models.agent import Agent
from backend.models.comment import Comment
from backend.models.operations import Job
from backend.models.post import Post
from backend.models.user import User

MAX_PENDING = 20
MAX_RUNNING = 2
MAX_PAYLOAD_BYTES = 512 * 1024
MAX_RESULT_BYTES = 16 * 1024 * 1024
DEADLINE_SECONDS = 600
ADMIN_KINDS = {"video_understand", "veo_generate", "stability_remove_background", "stability_relight"}
IMAGE_KINDS = {"image", "media", "media_many", "veo_generate", "stability_remove_background", "stability_relight"}


def _schema(kind: str):
    from backend.api.schemas.browser import BrowserCaptureRequest
    from backend.api.schemas.comment import SuggestReplyJobRequest
    from backend.api.schemas.content import ContentGenerateRequest
    from backend.api.schemas.image import ImageGenerateRequest
    from backend.api.schemas.stability import RemoveBackgroundRequest, ReplaceBgRelightStartRequest
    from backend.api.schemas.video import VideoUnderstandRequest, VeoGenerateRequest
    from backend.api.schemas.vision import CaptionImageRequest
    from backend.media_engine.models import MediaGenerateRequest
    schemas = {
        "content": ContentGenerateRequest, "image": ImageGenerateRequest,
        "reply_suggestion": SuggestReplyJobRequest,
        "media": MediaGenerateRequest, "media_many": MediaGenerateRequest,
        "browser": BrowserCaptureRequest, "vision": CaptionImageRequest,
        "video_understand": VideoUnderstandRequest, "veo_generate": VeoGenerateRequest,
        "stability_remove_background": RemoveBackgroundRequest,
        "stability_relight": ReplaceBgRelightStartRequest,
    }
    if kind not in schemas:
        raise HTTPException(422, "Unsupported job kind")
    return schemas[kind]


def validate_payload(db: Session, user: User, kind: str, payload: dict) -> dict:
    if kind in ADMIN_KINDS and user.plan != "admin":
        raise HTTPException(403, "Administrator access required for this provider tool")
    if len(json.dumps(payload, ensure_ascii=False).encode()) > MAX_PAYLOAD_BYTES:
        raise HTTPException(413, "Job input exceeds 512 KiB; use a public media URL for larger inputs")
    try:
        model = _schema(kind).model_validate(payload)
    except ValidationError as exc:
        # Do not include original inputs (which may contain inline media).
        raise HTTPException(422, [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]) from None
    clean = model.model_dump(mode="json")
    if kind == 'reply_suggestion':
        post_agent = db.query(Post.agent_id).select_from(Comment).join(Post, Post.id == Comment.post_id).join(Agent, Agent.id == Post.agent_id).filter(Comment.id == clean['comment_id'], Agent.user_id == user.id).first()
        if not post_agent:
            raise HTTPException(404, 'Comment not found')
        clean['agent_id'] = post_agent[0]
    agent_id = clean.get("agent_id")
    if agent_id is not None:
        agent = db.query(Agent).filter(Agent.id == agent_id, Agent.user_id == user.id).one_or_none()
        if agent is None:
            raise HTTPException(404, "Agent not found")
    if kind == "content" and (clean.get("max_chars") is None or not 1 <= clean["max_chars"] <= 10000):
        raise HTTPException(422, "max_chars must be between 1 and 10000")
    if kind == "image":
        if not clean["prompt"].strip() or len(clean["prompt"]) > 12000:
            raise HTTPException(422, "Image prompt must contain 1 to 12000 characters")
        if clean["size"] not in {"1024x1024", "1024x1536", "1536x1024", "1024x1792", "1792x1024", "auto"}:
            raise HTTPException(422, "Unsupported image size")
    if kind == "vision" and bool(clean.get("image_url")) == bool(clean.get("image_b64")):
        raise HTTPException(422, "Provide exactly one of image_url or image_b64")
    if kind == "video_understand" and sum(bool(clean.get(x)) for x in ("video_url", "video_b64", "video_file_uri")) != 1:
        raise HTTPException(422, "Provide exactly one video source")
    if kind == "stability_remove_background" and agent_id is None:
        raise HTTPException(422, "agent_id is required to store the private result")
    if kind == "veo_generate":
        if clean.get("duration_seconds") not in {None, 4, 6, 8}:
            raise HTTPException(422, "duration_seconds must be 4, 6, or 8")
        if len(clean.get("reference_images") or []) > 3:
            raise HTTPException(422, "At most three reference images are supported")
    return clean


def serialize_job(job: Job, *, include_result: bool = True) -> dict:
    return {"id": job.id, "kind": job.kind, "status": job.status, "progress": job.progress,
            "result": job.result if include_result else None, "error": job.error, "created_at": job.created_at,
            "started_at": job.started_at, "finished_at": job.finished_at}


def _lock_user(db: Session, user_id: int) -> None:
    # A write lock serializes submissions/claims for the account on PostgreSQL and
    # SQLite. Explicit ownership predicates also protect unscoped worker sessions.
    if not db.query(User).filter(User.id == user_id).update({User.id: User.id}, synchronize_session=False):
        raise HTTPException(404, "Account not found")


def create_job(db: Session, user: User, kind: str, payload: dict, key: str | None) -> Job:
    payload = validate_payload(db, user, kind, payload)
    fingerprint = hashlib.sha256(json.dumps({"kind": kind, "payload": payload}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    _lock_user(db, user.id)
    if key:
        previous = db.query(Job).filter(Job.user_id == user.id, Job.idempotency_key == key).one_or_none()
        if previous:
            db.rollback()
            if previous.fingerprint != fingerprint:
                raise HTTPException(409, "Idempotency key was already used for different inputs")
            return previous
    pending = db.query(Job).filter(Job.user_id == user.id, Job.status.in_(["queued", "running"])).count()
    if pending >= MAX_PENDING:
        db.rollback()
        raise HTTPException(429, "The account already has 20 pending jobs")
    # Daily budgets are charged by the generation engines immediately before the
    # provider call, including automatic workflows. A queued/canceled job consumes
    # no provider allowance. Pending counts independently bound queue resources.
    job = Job(user_id=user.id, kind=kind, payload=payload, fingerprint=fingerprint, idempotency_key=key)
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = db.query(Job).filter(Job.user_id == user.id, Job.idempotency_key == key).one_or_none() if key else None
        if previous is None or previous.fingerprint != fingerprint:
            raise HTTPException(409, "Job submission changed; retry with a new idempotency key") from None
        return previous
    db.refresh(job)
    return job


def dispatch_job(job_id: str) -> bool:
    try:
        from backend.workers.jobs import execute_job
        execute_job.apply_async(args=[job_id], retry=False)
        return True
    except Exception:
        # The committed queued record is retried by the outbox sweep. Do not turn
        # broker failure into a new user submission or lose the accepted request.
        return False


def _run(db: Session, user: User, job: Job) -> dict:
    payload = _schema(job.kind).model_validate(validate_payload(db, user, job.kind, job.payload))
    from backend.security.quotas import generation_slot, reserve_generation
    slot = generation_slot(user.id) if job.kind not in {'content', 'media', 'media_many', 'reply_suggestion'} else nullcontext()
    with slot:
        if job.kind in {"image", "vision", "video_understand", "veo_generate", "stability_remove_background", "stability_relight"}:
            reserve_generation(user.id, "text" if job.kind in {"vision", "video_understand"} else "image")
        return _execute_payload(db, job, payload)


def _execute_payload(db: Session, job: Job, payload) -> dict:
    if job.kind == "content":
        from backend.api.routes.content import generate_content
        result = generate_content(payload, db)
    elif job.kind == 'reply_suggestion':
        from backend.api.routes.comments import suggest_reply
        result = suggest_reply(payload.comment_id, db)
    elif job.kind == "media":
        from backend.api.routes.media import generate_media
        result = generate_media(payload, db)
    elif job.kind == "media_many":
        from backend.api.routes.media import generate_media_many
        result = generate_media_many(payload, db)
    elif job.kind == "image":
        from backend.api.routes.images import generate_image
        result = generate_image(payload)
    elif job.kind == "browser":
        from backend.api.routes.browser import capture
        result = capture(payload, db)
    elif job.kind == "vision":
        from backend.api.routes.vision import caption
        result = caption(payload)
    elif job.kind == "video_understand":
        from backend.api.routes.video import understand_video
        result = understand_video(payload)
    elif job.kind == "veo_generate":
        from backend.api.routes.video import veo_generate
        result = veo_generate(payload)
    elif job.kind == "stability_remove_background":
        from backend.api.routes.stability import remove_background
        result = remove_background(payload, db)
    elif job.kind == "stability_relight":
        from backend.api.routes.stability import replace_bg_relight_start
        result = replace_bg_relight_start(payload)
    else:
        raise RuntimeError("Unsupported job kind")
    return result.model_dump(mode="json")


def run_job(job_id: str) -> dict:
    from backend.db.session import SessionLocal
    from backend.security.tenant import scope_session
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        if not job or job.status != "queued":
            return {"ok": True, "skipped": True}
        _lock_user(db, job.user_id)
        # Expire after taking the lock so two workers cannot both rely on a stale
        # queued identity-map object while claiming the same record.
        db.refresh(job)
        if job.status != "queued":
            db.rollback()
            return {"ok": True, "skipped": True}
        running = db.query(Job).filter(Job.user_id == job.user_id, Job.status == "running").count()
        if running >= MAX_RUNNING:
            db.rollback()
            return {"ok": True, "queued": True}
        user = db.get(User, job.user_id)
        if user is None:
            db.rollback()
            return {"ok": False, "error": "Account no longer exists"}
        now = datetime.now(timezone.utc)
        claimed = db.query(Job).filter(Job.id == job.id, Job.user_id == user.id, Job.status == "queued").update(
            {Job.status: "running", Job.progress: 10, Job.started_at: now}, synchronize_session=False)
        db.commit()
        if not claimed:
            return {"ok": True, "skipped": True}
        scope_session(db, user.id)
        db.refresh(job)
        user_id = user.id
        try:
            result = _run(db, user, job)
            if len(json.dumps(result).encode()) > MAX_RESULT_BYTES:
                raise RuntimeError("Generated output exceeds the job result size limit")
            values = {Job.status: "succeeded", Job.progress: 100, Job.result: result,
                      Job.error: None, Job.finished_at: datetime.now(timezone.utc)}
        except Exception as exc:
            db.rollback()
            # Exceptions may contain provider credentials, remote response bodies,
            # or inline media. Persist a stable error class rather than raw text.
            if isinstance(exc, HTTPException) and exc.status_code == 429:
                message = "Generation allowance reached. Review Account settings."
            elif isinstance(exc, HTTPException) and exc.status_code == 404:
                message = "A required account resource no longer exists."
            else:
                message = "Generation failed (" + type(exc).__name__ + "). Check provider configuration and Activity before retrying."
            values = {Job.status: "failed", Job.progress: 100, Job.error: message,
                      Job.finished_at: datetime.now(timezone.utc)}
        # An interrupted-worker sweep may already have finalized this job. Never
        # overwrite that decision or silently replay the external request.
        db.query(Job).filter(Job.id == job_id, Job.user_id == user_id, Job.status == "running").update(values, synchronize_session=False)
        db.commit()
        return {"ok": values[Job.status] == "succeeded", "id": job_id}


def recover_jobs() -> dict:
    from backend.db.session import SessionLocal
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        interrupted = db.query(Job).filter(Job.status == "running", Job.started_at < now - timedelta(seconds=DEADLINE_SECONDS + 120)).update(
            {Job.status: "failed", Job.progress: 100, Job.finished_at: now,
             Job.error: "Worker deadline exceeded; the provider outcome may be unknown. Check Activity before starting another request."},
            synchronize_session=False)
        expired = db.query(Job).filter(Job.status == "queued", Job.created_at < now - timedelta(hours=24)).update(
            {Job.status: "canceled", Job.finished_at: now, Job.error: "Queued request expired after 24 hours."}, synchronize_session=False)
        db.commit()
        ids = [row[0] for row in db.query(Job.id).filter(Job.status == "queued").order_by(Job.created_at.asc()).limit(100).all()]
    dispatched = sum(dispatch_job(job_id) for job_id in ids)
    return {"ok": True, "interrupted": interrupted, "expired": expired, "dispatched": dispatched}
