"""Account activity, actionable delivery alerts, and measured content insights."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from unicodedata import normalize

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import Integer, String, and_, case, cast, func, literal, or_, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.agent_action_log import AgentActionLog
from backend.models.analytics import Analytics
from backend.models.comment import Comment
from backend.models.operations import AlertAcknowledgement, Job, ReplyAttempt, SecurityEvent, WorkerPulse
from backend.models.page import Page
from backend.models.post import Post
from backend.security.auth import require_user
from config.settings import settings

router = APIRouter()
MAX_EXPORT_ROWS = 10000
MAX_EXPORT_BYTES = 16 * 1024 * 1024


def _filter_values(value: str | None, name: str) -> list[str]:
    if not value:
        return []
    values = [item.strip() for item in value.split(",")]
    if len(values) > 20 or any(not item or len(item) > 32 for item in values):
        raise HTTPException(422, f"Invalid {name} filter")
    return values


def _pagination(limit: int, offset: int) -> None:
    if not 1 <= limit <= 200 or not 0 <= offset <= 10000:
        raise HTTPException(422, "limit must be 1 to 200 and offset must be 0 to 10000")


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc)
    except ValueError:
        raise HTTPException(422, "Dates must use ISO 8601 with a UTC offset") from None


def _range(from_iso, to_iso):
    start, end = _time(from_iso), _time(to_iso)
    if start and end and start >= end:
        raise HTTPException(422, "from_iso must be before to_iso")
    return start, end


class EventFilters:
    def __init__(self, agent_id: int | None = None, page_id: int | None = None,
                 status: str | None = None, kind: str | None = None,
                 from_iso: str | None = None, to_iso: str | None = None):
        self.agent_id, self.page_id = agent_id, page_id
        self.status = _filter_values(status, "status")
        self.kind = _filter_values(kind, "event type")
        self.start, self.end = _range(from_iso, to_iso)


def _columns(identifier, kind, status, label, detail, created_at, target_id, agent_name=None,
             page_name=None, agent_id=None, page_id=None):
    return [identifier.label("id"), kind.label("kind"), status.label("status"), label.label("label"),
            detail.label("detail"), created_at.label("created_at"), cast(target_id, String).label("target_id"),
            (agent_name if agent_name is not None else literal(None, String)).label("agent_name"),
            (page_name if page_name is not None else literal(None, String)).label("page_name"),
            (agent_id if agent_id is not None else literal(None, Integer)).label("agent_id"),
            (page_id if page_id is not None else literal(None, Integer)).label("page_id")]


def _post_source(user_id: int, *, alerts: bool = False):
    status = Post.post_status
    key = literal("post:") + cast(Post.id, String)
    if alerts:
        key = key + literal(":") + status + literal(":") + cast(Post.revision, String)
    detail = case(
        (status == "uncertain", "Check Facebook before reconciling this post. Delivery could not be confirmed."),
        (status == "failed", "Publishing failed. Review the post and its connection in Content Studio."),
        else_="Open the post in Content Studio to review its current state.")
    query = select(*_columns(key, literal("post"), status, literal("Post delivery"), detail,
        func.coalesce(Post.published_time, Post.publish_started_at, Post.scheduled_time, Post.approved_at), Post.id,
        Agent.name, Page.page_name, Agent.id, Page.id)).select_from(Post).join(Agent, Agent.id == Post.agent_id).join(Page, Page.id == Post.page_id).where(
            Agent.user_id == user_id, Page.user_id == user_id)
    return query.where(status.in_(["failed", "uncertain"])) if alerts else query


def _reply_source(user_id: int, *, alerts: bool = False):
    key = literal("comment:") + cast(Comment.id, String)
    if alerts:
        key = key + literal(":") + Comment.reply_status + literal(":") + func.coalesce(cast(Comment.reply_started_at, String), literal("initial"))
    detail = case((Comment.reply_status == "uncertain", "Check the thread on Facebook before reconciling this reply."),
                  (Comment.reply_status == "failed", "The reply failed. Review it in Comments Center."),
                  else_="Open the comment thread to review the reply.")
    query = select(*_columns(key, literal("reply"), Comment.reply_status, literal("Comment reply"), detail,
        func.coalesce(Comment.replied_at, Comment.reply_started_at, Comment.created_at), Comment.id,
        Agent.name, Page.page_name, Agent.id, Page.id)).select_from(Comment).join(Post, Post.id == Comment.post_id).join(Agent, Agent.id == Post.agent_id).join(Page, Page.id == Post.page_id).where(
            Agent.user_id == user_id, Page.user_id == user_id)
    return query.where(Comment.reply_status.in_(["failed", "uncertain"])) if alerts else query


def _job_source(user_id: int, *, alerts: bool = False):
    agent_ref = Job.payload["agent_id"].as_integer()
    key = literal("job:") + Job.id
    if alerts:
        key = key + literal(":") + Job.status
    detail = case((Job.status == "failed", "Generation failed. Review the job result before submitting another request."),
                  else_="Generation request: " + Job.kind)
    query = select(*_columns(key, literal("job"), Job.status, literal("Generation job"), detail,
        func.coalesce(Job.finished_at, Job.started_at, Job.created_at), Job.id,
        Agent.name, Page.page_name, Agent.id, Page.id)).select_from(Job).outerjoin(Agent, and_(Agent.id == agent_ref, Agent.user_id == user_id)).outerjoin(Page, and_(Page.id == Agent.page_id, Page.user_id == user_id)).where(Job.user_id == user_id)
    return query.where(Job.status == "failed") if alerts else query


def _health_sources(user_id: int):
    issue_id = literal("credential:") + cast(Page.id, String) + literal(":") + cast(Page.credential_issue_at, String)
    credential = select(*_columns(
        issue_id, literal("credential"), literal("reconnect"), literal("Facebook Page connection expired or invalid"),
        literal("Facebook rejected the credential. Reconnect the Page before attempting another delivery."),
        Page.credential_issue_at, Page.id, page_name=Page.page_name, page_id=Page.id,
    )).select_from(Page).where(Page.user_id == user_id, Page.credential_issue_at.is_not(None))
    if settings.celery_always_eager:
        return [credential]

    now = datetime.now(timezone.utc)
    thresholds = {"post_scheduler_worker.tick": 15, "jobs.recover": 15}
    if settings.orchestrator_enabled:
        thresholds["orchestrator.tick"] = 15
    else:
        thresholds.update({"scheduler.tick": 20, "comment_monitor_worker.tick": 15, "analytics_collector_worker.tick": 35})
    stale = or_(*(and_(WorkerPulse.name == name, WorkerPulse.seen_at < now - timedelta(minutes=delay))
                  for name, delay in thresholds.items()))
    active_agents = select(Agent.id).where(Agent.user_id == user_id, Agent.status == "active").exists()
    pending_jobs = select(Job.id).where(Job.user_id == user_id, Job.status.in_(["queued", "running"])).exists()
    affected = case((WorkerPulse.name == "jobs.recover", pending_jobs), else_=active_agents)
    worker_id = literal("worker:") + WorkerPulse.name + literal(":") + cast(WorkerPulse.seen_at, String)
    label = case(
        (WorkerPulse.name == "jobs.recover", "Generation worker heartbeat is overdue"),
        (WorkerPulse.name == "post_scheduler_worker.tick", "Publishing worker heartbeat is overdue"),
        (WorkerPulse.name == "comment_monitor_worker.tick", "Comment worker heartbeat is overdue"),
        (WorkerPulse.name == "analytics_collector_worker.tick", "Analytics worker heartbeat is overdue"),
        else_="Automation worker heartbeat is overdue",
    )
    worker = select(*_columns(
        worker_id, literal("worker"), literal("stale"), label,
        literal("A previously observed worker stopped reporting. Ask the service administrator to check the worker and queue."),
        WorkerPulse.seen_at, WorkerPulse.name,
    )).select_from(WorkerPulse).where(stale, affected)
    return [credential, worker]


def _alert_sources(user_id: int):
    now = datetime.now(timezone.utc)
    publish_deadline = func.coalesce(Post.scheduled_time, Post.approved_at)
    overdue = select(*_columns(literal("overdue:post:") + cast(Post.id, String) + literal(":") + cast(Post.revision, String),
        literal("post"), literal("overdue"), literal("Scheduled post is overdue"),
        literal("This post is more than 15 minutes overdue. Check approval, agent state, and scheduler health."),
        publish_deadline, Post.id, Agent.name, Page.page_name, Agent.id, Page.id)).select_from(Post).join(Agent, Agent.id == Post.agent_id).join(Page, Page.id == Post.page_id).where(
            Agent.user_id == user_id, Page.user_id == user_id, Post.post_status.in_(["scheduled", "queued"]),
            publish_deadline < now - timedelta(minutes=15))
    job_running = Job.status == "running"
    started_at = func.coalesce(Job.started_at, Job.created_at)
    job_alert_key = case((job_running, "delayed:job:"), else_="stalled:job:") + Job.id
    job_alert_label = case((job_running, "Generation is past its execution deadline"), else_="Generation queue needs attention")
    job_alert_detail = case(
        (job_running, "The worker has not reported a result. Check worker recovery before starting another request."),
        else_="This request has waited more than 10 minutes. Check the content worker and queue connection.",
    )
    stalled = select(*_columns(job_alert_key, literal("job"), literal("stalled"), job_alert_label,
        job_alert_detail, started_at, Job.id, Agent.name, Page.page_name, Agent.id, Page.id)).select_from(Job).outerjoin(
            Agent, and_(Agent.id == Job.payload["agent_id"].as_integer(), Agent.user_id == user_id)).outerjoin(
            Page, and_(Page.id == Agent.page_id, Page.user_id == user_id)).where(
                Job.user_id == user_id, or_(
                    and_(Job.status == "queued", Job.created_at < now - timedelta(minutes=10)),
                    and_(job_running, started_at < now - timedelta(minutes=12)),
                ))
    return [_post_source(user_id, alerts=True), _reply_source(user_id, alerts=True), _job_source(user_id, alerts=True), overdue, stalled, *_health_sources(user_id)]


def _activity_sources(user_id: int):
    actions = select(*_columns(literal("action:") + cast(AgentActionLog.id, String), literal("action"), literal("completed"),
        AgentActionLog.action_type, literal("Agent action recorded"), AgentActionLog.created_at, AgentActionLog.target_id,
        Agent.name, Page.page_name, Agent.id, Page.id)).select_from(AgentActionLog).join(Agent, Agent.id == AgentActionLog.agent_id).join(Page, Page.id == Agent.page_id).where(Agent.user_id == user_id, Page.user_id == user_id)
    attempts = select(*_columns(literal("reply-attempt:") + ReplyAttempt.id, literal("reply_attempt"), ReplyAttempt.status,
        literal("Reply delivery attempt"), literal("Durable delivery record"), func.coalesce(ReplyAttempt.finished_at, ReplyAttempt.created_at),
        Comment.id, Agent.name, Page.page_name, Agent.id, Page.id)).select_from(ReplyAttempt).join(Comment, Comment.id == ReplyAttempt.comment_id).join(
            Post, Post.id == Comment.post_id).join(Agent, Agent.id == Post.agent_id).join(Page, Page.id == Post.page_id).where(
                ReplyAttempt.user_id == user_id, Agent.user_id == user_id, Page.user_id == user_id)
    security = select(*_columns(literal("security:") + cast(SecurityEvent.id, String), literal("security"), literal("recorded"),
        SecurityEvent.event_type, SecurityEvent.detail, SecurityEvent.created_at, SecurityEvent.id)).where(SecurityEvent.user_id == user_id)
    return [_post_source(user_id), _reply_source(user_id), _job_source(user_id), actions, attempts, security, *_health_sources(user_id)]


def _events(db: Session, sources: list, *, limit: int, offset: int, filters: EventFilters,
            alert_user_id: int | None = None, unacknowledged_only: bool = False):
    events = union_all(*sources).subquery()
    query = select(events)
    if alert_user_id is not None:
        acknowledged = select(AlertAcknowledgement.id).where(AlertAcknowledgement.user_id == alert_user_id, AlertAcknowledgement.alert_key == events.c.id).exists()
        query = query.add_columns(acknowledged.label("acknowledged"))
        if unacknowledged_only:
            query = query.where(~acknowledged)
    if filters.agent_id is not None:
        query = query.where(events.c.agent_id == filters.agent_id)
    if filters.page_id is not None:
        query = query.where(events.c.page_id == filters.page_id)
    if filters.status:
        query = query.where(events.c.status.in_(filters.status))
    if filters.kind:
        query = query.where(events.c.kind.in_(filters.kind))
    if filters.start:
        query = query.where(events.c.created_at >= filters.start)
    if filters.end:
        query = query.where(events.c.created_at < filters.end)
    rows = db.execute(query.order_by(events.c.created_at.desc().nullslast(), events.c.id.desc()).offset(offset).limit(limit)).mappings()
    return [dict(row) for row in rows]


@router.get("/activity")
def activity(request: Request, limit: int = 50, offset: int = 0, filters: EventFilters = Depends(), db: Session = Depends(get_db)) -> dict:
    _pagination(limit, offset)
    user = require_user(request)
    return {"items": _events(db, _activity_sources(user.id), limit=limit, offset=offset, filters=filters), "offset": offset, "limit": limit}


@router.get("/alerts")
def alerts(request: Request, limit: int = 50, offset: int = 0, unacknowledged_only: bool = False,
           filters: EventFilters = Depends(), db: Session = Depends(get_db)) -> dict:
    _pagination(limit, offset)
    user = require_user(request)
    return {"items": _events(db, _alert_sources(user.id), limit=limit, offset=offset, filters=filters, alert_user_id=user.id,
                             unacknowledged_only=unacknowledged_only), "offset": offset, "limit": limit}


@router.get("/filters")
def filters(request: Request, db: Session = Depends(get_db)) -> dict:
    user = require_user(request)
    pages = db.execute(select(Page.id, Page.page_name, Page.page_id).where(Page.user_id == user.id).order_by(Page.page_name, Page.id).limit(300))
    agents = db.execute(select(Agent.id, Agent.name, Agent.page_id).where(Agent.user_id == user.id).order_by(Agent.name, Agent.id).limit(300))
    return {"pages": [{"id": row.id, "name": row.page_name or row.page_id} for row in pages],
            "agents": [dict(row) for row in agents.mappings()]}


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    if len(alert_id) > 160:
        raise HTTPException(404, "Alert not found")
    user = require_user(request)
    events = union_all(*_alert_sources(user.id)).subquery()
    if db.execute(select(events.c.id).where(events.c.id == alert_id).limit(1)).first() is None:
        raise HTTPException(404, "Alert not found")
    existing = db.query(AlertAcknowledgement).filter_by(user_id=user.id, alert_key=alert_id).first()
    if existing is None:
        db.add(AlertAcknowledgement(user_id=user.id, alert_key=alert_id))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # Concurrent acknowledgement is already complete.
    return {"ok": True, "id": alert_id, "acknowledged": True}


def _latest_analytics():
    return select(Analytics.post_id, Analytics.likes, Analytics.comments, Analytics.shares, Analytics.impressions,
        Analytics.engagement_rate, Analytics.timestamp,
        func.row_number().over(partition_by=Analytics.post_id, order_by=(Analytics.timestamp.desc(), Analytics.id.desc())).label("rank")).subquery()


@router.get("/recommendations")
def recommendations(request: Request, agent_id: int | None = None, page_id: int | None = None,
                    days: int = 30, db: Session = Depends(get_db)) -> dict:
    if not 1 <= days <= 365:
        raise HTTPException(422, "days must be between 1 and 365")
    user = require_user(request)
    latest = _latest_analytics()
    since = datetime.now(timezone.utc) - timedelta(days=days)
    query = select(Post.content_type, func.count(Post.id).label("sample_size"), func.avg(latest.c.engagement_rate).label("avg_engagement_rate")).select_from(Post).join(
        Agent, Agent.id == Post.agent_id).join(Page, Page.id == Post.page_id).join(latest, and_(latest.c.post_id == Post.id, latest.c.rank == 1)).where(
            Agent.user_id == user.id, Page.user_id == user.id, Post.post_status == "published", Post.published_time >= since,
            latest.c.timestamp >= since, latest.c.impressions > 0, latest.c.engagement_rate >= 0)
    if agent_id is not None:
        query = query.where(Post.agent_id == agent_id)
    if page_id is not None:
        query = query.where(Post.page_id == page_id)
    query = query.group_by(Post.content_type).having(func.count(Post.id) >= 3).order_by(func.avg(latest.c.engagement_rate).desc(), Post.content_type.asc()).limit(50)
    items = []
    for row in db.execute(query).mappings():
        items.append({**dict(row), "recommendation": f"Based on {row['sample_size']} measured posts. Test this format again and compare its next results."})
    return {"items": items, "days": days, "minimum_samples": 3,
            "message": "Recommendations use each post's latest measured snapshot. At least three published posts with impressions are required per format."}


def _csv_cell(value, zone=timezone.utc):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).astimezone(zone).isoformat()
    if not isinstance(value, str):
        return value
    # Spreadsheet engines may ignore leading spaces/control characters when
    # interpreting formulas. Prefix the entire untrusted value, not only '='.
    trimmed = normalize("NFKC", value).lstrip().lstrip("\x00\ufeff").lstrip()
    return "'" + value if trimmed.startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")) else value


@router.get("/export.csv")
def export_csv(request: Request, agent_id: int | None = None, page_id: int | None = None,
               from_iso: str | None = None, to_iso: str | None = None, status: str | None = None,
               include_metadata: bool = False, db: Session = Depends(get_db)) -> Response:
    user = require_user(request)
    start, end = _range(from_iso, to_iso)
    statuses = _filter_values(status, "status")
    latest = _latest_analytics()
    event_time = func.coalesce(Post.published_time, Post.scheduled_time)
    base = select(Post.id).select_from(Post).join(Agent, Agent.id == Post.agent_id).join(Page, Page.id == Post.page_id).where(Agent.user_id == user.id, Page.user_id == user.id)
    if agent_id is not None:
        base = base.where(Post.agent_id == agent_id)
    if page_id is not None:
        base = base.where(Post.page_id == page_id)
    if statuses:
        base = base.where(Post.post_status.in_(statuses))
    if start:
        base = base.where(event_time >= start)
    if end:
        base = base.where(event_time < end)
    count = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    if count > MAX_EXPORT_ROWS:
        raise HTTPException(413, "Export exceeds 10000 posts; narrow the agent or date range")
    query = select(Post.id, Agent.name.label("agent"), Page.page_name.label("page"), Post.content_type, Post.post_status,
        Post.content, Post.approved, Post.scheduled_time, Post.published_time, Post.platform_post_id,
        latest.c.likes, latest.c.comments, latest.c.shares, latest.c.impressions, latest.c.engagement_rate).select_from(Post).join(
            Agent, Agent.id == Post.agent_id).join(Page, Page.id == Post.page_id).outerjoin(latest, and_(latest.c.post_id == Post.id, latest.c.rank == 1)).where(Post.id.in_(base)).order_by(Post.id.asc())
    columns = ["post_id", "agent", "page", "content_type", "status", "content", "approved", "scheduled_time",
               "published_time", "platform_post_id", "likes", "comments", "shares", "impressions", "engagement_rate"]
    context = []
    report_zone = timezone.utc
    if include_metadata:
        report_zone = ZoneInfo(user.timezone)
        query = query.add_columns(latest.c.timestamp.label("metrics_sampled_at"))
        columns.extend(["metrics_sampled_at", "report_timezone", "filter_page_id", "filter_agent_id", "filter_status",
                        "from_inclusive_utc", "to_exclusive_utc", "metric_definitions"])
        context = [user.timezone, page_id, agent_id, status, _csv_cell(start), _csv_cell(end),
                   "Latest stored Facebook snapshot. Likes, comments and shares are counts. Impressions are displays. "
                   "Engagement rate is a ratio: (likes + comments + shares) / impressions."]
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(columns)
    # Stream database rows into a bounded buffer, rather than materializing every
    # content body. The response is emitted only once all limits have passed.
    for row in db.execute(query.execution_options(yield_per=1)):
        writer.writerow([_csv_cell(value, report_zone) for value in (*row, *context)])
        if output.tell() > MAX_EXPORT_BYTES:
            raise HTTPException(413, "Export exceeds 16 MiB; narrow the agent or date range")
    body = output.getvalue().encode("utf-8-sig")
    if len(body) > MAX_EXPORT_BYTES:
        raise HTTPException(413, "Export exceeds 16 MiB; narrow the agent or date range")
    return Response(content=body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="social-manager-posts.csv"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
