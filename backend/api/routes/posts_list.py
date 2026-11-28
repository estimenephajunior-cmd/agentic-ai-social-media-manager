from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session
from backend.api.routes.posts import post_response
from backend.db.session import get_db
from backend.models.post import Post

router = APIRouter()


def parse_time(raw: str) -> datetime:
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    except ValueError:
        raise HTTPException(422, "Dates must use ISO 8601 format") from None


@router.get("")
def list_posts(agent_id: int | None = None, page_id: int | None = None, status: str | None = None,
               approved: bool | None = None, since_iso: str | None = None, limit: int = 50,
               offset: int = 0, q: str | None = None, from_iso: str | None = None,
               to_iso: str | None = None, order: str = "newest", db: Session = Depends(get_db)) -> list:
    if not 1 <= limit <= 200 or not 0 <= offset <= 100000 or order not in {"newest", "scheduled"}:
        raise HTTPException(422, "Invalid pagination or ordering")
    query = db.query(Post)
    if agent_id is not None: query = query.filter(Post.agent_id == agent_id)
    if page_id is not None: query = query.filter(Post.page_id == page_id)
    if status:
        statuses = status.split(",")
        query = query.filter(Post.post_status.in_(statuses))
    if approved is not None: query = query.filter(Post.approved == approved)
    if since_iso: query = query.filter(Post.published_time >= parse_time(since_iso))
    if from_iso: query = query.filter(Post.scheduled_time >= parse_time(from_iso))
    if to_iso: query = query.filter(Post.scheduled_time < parse_time(to_iso))
    if q: query = query.filter(Post.content.ilike("%" + q[:200].replace("%", "\\%").replace("_", "\\_") + "%", escape="\\"))
    query = query.order_by(Post.scheduled_time.asc(), Post.id.asc()) if order == "scheduled" else query.order_by(Post.id.desc())
    return [post_response(post) for post in query.offset(offset).limit(limit).all()]
