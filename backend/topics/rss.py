from __future__ import annotations

from datetime import datetime, timezone

import feedparser
from sqlalchemy.orm import Session

from backend.models.topic import Topic
from backend.models.topic_source import TopicSource
from backend.security.http import safe_get


def fetch_feed(url: str):
    response = safe_get(url, timeout=15, max_bytes=2 * 1024 * 1024)
    response.raise_for_status()
    return feedparser.parse(response.content)


def _parse_dt(entry: dict) -> datetime | None:
    # feedparser may provide published_parsed (time.struct_time)
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return None
    try:
        return datetime(*t[:6], tzinfo=timezone.utc)
    except Exception:
        return None


def ingest_rss_for_source(*, db: Session, source: TopicSource, max_items: int = 30) -> int:
    """
    Fetch an RSS/Atom feed and insert new topics for the agent.

    Deduping is done by URL when present, otherwise by title.
    """
    if not source.enabled:
        return 0
    url = str((source.config or {}).get("url") or "").strip()
    if not url:
        return 0

    parsed = fetch_feed(url)
    entries = list(parsed.entries or [])

    # If the stored URL is a normal webpage (or an invalid feed), try one-time discovery as a fallback.
    # This helps when a user pastes something like `https://example.com/news` or `.../rss` that redirects.
    if not entries:
        try:
            from backend.topics.discovery import discover_feeds, pick_best_feed  # lazy import

            _normalized, found = discover_feeds(url, max_candidates=6)
            best = pick_best_feed(found)
            if best and best != url:
                parsed2 = fetch_feed(best)
                entries2 = list(parsed2.entries or [])
                if entries2:
                    parsed = parsed2
                    entries = entries2
                    # Persist the working feed URL for next ingests.
                    cfg = dict(source.config or {})
                    cfg["url"] = best
                    source.config = cfg
                    db.add(source)
                    db.commit()
        except Exception:
            # Discovery is best-effort; ingestion should not crash because of it.
            pass

    if getattr(parsed, "bozo", False):
        # If feed is malformed, feedparser sets bozo_exception; we still try best-effort.
        pass

    inserted = 0
    entries = (entries or [])[:max_items]
    for e in entries:
        title = str(getattr(e, "title", "") or "").strip()
        link = str(getattr(e, "link", "") or "").strip() or None
        if not title:
            continue

        # Dedup (agent + link) or (agent + title)
        q = db.query(Topic).filter(Topic.agent_id == source.agent_id)
        if link:
            exists = q.filter(Topic.url == link).first()
        else:
            exists = q.filter(Topic.title == title).first()
        if exists:
            continue

        published_at = _parse_dt(e if isinstance(e, dict) else getattr(e, "__dict__", {}))

        db.add(
            Topic(
                agent_id=source.agent_id,
                source_id=source.id,
                title=title,
                url=link,
                published_at=published_at,
                status="new",
                created_at=datetime.now(timezone.utc),
            )
        )
        inserted += 1

    if inserted:
        db.commit()
    return inserted
