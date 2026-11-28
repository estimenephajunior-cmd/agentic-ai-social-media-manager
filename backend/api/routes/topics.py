from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.topic import (
    BulkDeleteTopicsRequest,
    DiscoverRssCandidate,
    DiscoverRssRequest,
    DiscoverRssResponse,
    SeedTopicsRequest,
    TopicResponse,
    TopicSourceCreateRequest,
    TopicSourceResponse,
)
from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.topic import Topic
from backend.models.topic_source import TopicSource
from backend.topics.rss import ingest_rss_for_source

router = APIRouter()

def _safe_discover_best_rss_url(raw_url: str, *, max_candidates: int) -> tuple[str, str | None, list]:
    """
    Best-effort RSS/Atom discovery.

    This must never prevent creating a source; discovery is a convenience.
    We import the discovery module lazily so missing optional deps don't break route imports.
    """
    raw = str(raw_url or "").strip()
    if not raw:
        return "", None, []
    try:
        from backend.topics.discovery import discover_feeds, pick_best_feed  # lazy import
    except Exception:
        return raw, None, []
    try:
        normalized, found = discover_feeds(raw, max_candidates=max_candidates)
        best = pick_best_feed(found)
        return normalized, best, list(found)
    except Exception:
        return raw, None, []


@router.post("/sources", response_model=TopicSourceResponse)
def create_source(payload: TopicSourceCreateRequest, db: Session = Depends(get_db)) -> TopicSourceResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    if payload.kind not in ["seed", "rss"]:
        raise HTTPException(status_code=400, detail="kind must be 'seed' or 'rss'")

    cfg = payload.config or {}
    # RSS convenience: keep creation fast and reliable. Discovery is handled via the explicit
    # `/topics/rss/discover` endpoint (called by the UI), not implicitly here.
    if payload.kind == "rss":
        raw = str((cfg or {}).get("url") or "").strip()
        if raw and not (raw.lower().startswith("http://") or raw.lower().startswith("https://")):
            cfg = dict(cfg)
            cfg["url"] = "https://" + raw.lstrip("/")

    src = TopicSource(agent_id=payload.agent_id, kind=payload.kind, config=cfg or {}, enabled=bool(payload.enabled))
    db.add(src)
    db.commit()
    db.refresh(src)
    return TopicSourceResponse(
        id=src.id,
        agent_id=src.agent_id,
        kind=src.kind,
        config=src.config or {},
        enabled=bool(src.enabled),
        created_at=src.created_at,
    )


@router.post("/rss/discover", response_model=DiscoverRssResponse)
def discover_rss(payload: DiscoverRssRequest) -> DiscoverRssResponse:
    """
    Given a URL (site/section/feed), attempt to discover working RSS/Atom feed URLs.

    This endpoint is used by the UI to turn links like:
    - /feed, /rss.xml, /atom, /feeds/posts/default
    - or a normal webpage URL
    into an actual feed URL that `feedparser` can ingest.
    """
    normalized, best, found = _safe_discover_best_rss_url(payload.url, max_candidates=10)
    return DiscoverRssResponse(
        input_url=normalized,
        best_url=best,
        candidates=[
            DiscoverRssCandidate(url=getattr(c, "url", ""), entries=int(getattr(c, "entries", 0) or 0), title=getattr(c, "title", None))
            for c in (found or [])
        ],
    )


@router.get("/sources", response_model=list[TopicSourceResponse])
def list_sources(agent_id: int, db: Session = Depends(get_db)) -> list[TopicSourceResponse]:
    rows = db.query(TopicSource).filter(TopicSource.agent_id == agent_id).order_by(TopicSource.id.desc()).all()
    return [
        TopicSourceResponse(
            id=s.id,
            agent_id=s.agent_id,
            kind=s.kind,
            config=s.config or {},
            enabled=bool(s.enabled),
            created_at=s.created_at,
        )
        for s in rows
    ]


@router.delete("/sources/{source_id}")
def delete_source(source_id: int, agent_id: int | None = None, db: Session = Depends(get_db)) -> dict:
    """
    Delete a topic source (RSS or seed). Optionally scope by agent_id.

    Note: deleting the source does not delete already-ingested topics.
    """
    q = db.query(TopicSource).filter(TopicSource.id == source_id)
    if agent_id is not None:
        q = q.filter(TopicSource.agent_id == agent_id)
    row = q.first()
    if not row:
        raise HTTPException(status_code=404, detail="Source not found")
    db.delete(row)
    db.commit()
    return {"ok": True, "deleted": 1}


@router.post("/seed")
def seed_topics(payload: SeedTopicsRequest, db: Session = Depends(get_db)) -> dict:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    topics = [str(t).strip() for t in (payload.topics or []) if str(t).strip()]
    if not topics:
        return {"ok": True, "inserted": 0}

    inserted = 0
    existing = {t.title for t in db.query(Topic).filter(Topic.agent_id == agent.id).all()}
    for title in topics:
        if title in existing:
            continue
        db.add(Topic(agent_id=agent.id, source_id=None, title=title, url=None, published_at=None, status="new"))
        inserted += 1
    if inserted:
        db.commit()
    return {"ok": True, "inserted": inserted}


@router.get("", response_model=list[TopicResponse])
def list_topics(agent_id: int, status: str | None = None, limit: int = 100, db: Session = Depends(get_db)) -> list[TopicResponse]:
    q = db.query(Topic).filter(Topic.agent_id == agent_id)
    if status:
        q = q.filter(Topic.status == status)
    rows = q.order_by(Topic.published_at.desc().nullslast(), Topic.id.desc()).limit(min(limit, 300)).all()
    return [
        TopicResponse(
            id=t.id,
            agent_id=t.agent_id,
            source_id=t.source_id,
            title=t.title,
            url=t.url,
            status=t.status,
            published_at=t.published_at,
            created_at=t.created_at,
        )
        for t in rows
    ]


@router.post("/ingest/rss")
def ingest_rss(agent_id: int | None = None, db: Session = Depends(get_db)) -> dict:
    q = db.query(TopicSource).filter(TopicSource.kind == "rss").filter(TopicSource.enabled == True)  # noqa: E712
    if agent_id is not None:
        q = q.filter(TopicSource.agent_id == agent_id)
    sources = q.all()

    total = 0
    for s in sources[:50]:
        total += ingest_rss_for_source(db=db, source=s, max_items=40)
    return {"ok": True, "sources": len(sources), "inserted": total}


@router.delete("/{topic_id}")
def delete_topic(topic_id: int, agent_id: int | None = None, db: Session = Depends(get_db)) -> dict:
    """
    Delete a single topic.

    `agent_id` is optional but recommended by clients to avoid deleting across agents.
    """
    q = db.query(Topic).filter(Topic.id == topic_id)
    if agent_id is not None:
        q = q.filter(Topic.agent_id == agent_id)
    row = q.first()
    if not row:
        raise HTTPException(status_code=404, detail="Topic not found")
    db.delete(row)
    db.commit()
    return {"ok": True, "deleted": 1}


@router.post("/bulk-delete")
def bulk_delete_topics(payload: BulkDeleteTopicsRequest, db: Session = Depends(get_db)) -> dict:
    """
    Bulk delete topics for an agent.

    This is used by the Topics UI for "delete selected".
    """
    ids = [int(x) for x in (payload.topic_ids or []) if int(x) > 0]
    if not ids:
        return {"ok": True, "deleted": 0}

    deleted = (
        db.query(Topic)
        .filter(Topic.agent_id == payload.agent_id)
        .filter(Topic.id.in_(ids))
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"ok": True, "deleted": int(deleted or 0)}
