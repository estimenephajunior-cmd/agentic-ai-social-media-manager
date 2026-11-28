from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.models.agent import Agent
from backend.models.topic import Topic
from backend.topics.bundler import TopicBundle, build_bundle


@dataclass(frozen=True)
class ClaimedTopicBundle:
    bundle_text: str
    selected: list[Topic]
    claimed_selected_ids: list[int]
    reused_selected_ids: list[int]


def recover_expired_topic_claims(*, db: Session, agent_id: int | None = None, user_id: int | None = None) -> int:
    """Recover interrupted generation leases without touching another tenant."""
    if agent_id is None and user_id is None:
        raise ValueError("Claim recovery requires an agent or user scope")
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
    q = db.query(Topic).filter(
        Topic.status == "claimed",
        (Topic.claimed_at.is_(None)) | (Topic.claimed_at < cutoff),
    )
    if agent_id is not None:
        q = q.filter(Topic.agent_id == agent_id)
    if user_id is not None:
        q = q.filter(Topic.agent_id.in_(db.query(Agent.id).filter(Agent.user_id == user_id)))
    count = q.update({Topic.status: "new", Topic.claimed_at: None}, synchronize_session=False)
    db.commit()
    return count


def _remember_claim(db: Session, row: Topic) -> None:
    # Retain the lease token across commits so an expired worker cannot release
    # or mark-used a topic subsequently reclaimed by another worker.
    db.info.setdefault("topic_claims", {})[row.id] = row.claimed_at


def _owned_topics_query(db: Session, topic_id: int):
    from sqlalchemy import or_
    q = db.query(Topic).filter(Topic.id == topic_id)
    claims = db.info.get("topic_claims", {})
    if topic_id in claims:
        q = q.filter(or_(Topic.status != "claimed", Topic.claimed_at == claims[topic_id]))
    else:
        q = q.filter(Topic.status != "claimed")
    return q


def claim_next_topic(*, db: Session, agent_id: int) -> Topic | None:
    """
    Atomically claim the next available topic for an agent.

    We mark it as 'claimed' so the scheduler/agents don't repeat it while generation happens.

    Callers should mark it as 'used' after a post is successfully created/scheduled/published.
    """
    recover_expired_topic_claims(db=db, agent_id=agent_id)
    q = db.query(Topic).filter(Topic.agent_id == agent_id)

    row = (
        q.filter(Topic.status == "new")
        .order_by(Topic.published_at.desc().nullslast(), Topic.id.asc())
        .with_for_update(skip_locked=True)
        .first()
    )

    # Fallback: recycle older used topics so agents don't stall when an RSS feed is quiet.
    # We avoid reusing recent items by applying a simple cooldown window.
    if not row:
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        row = (
            q.filter(Topic.status.in_(["used", "skipped"]))
            .filter((Topic.published_at.is_(None)) | (Topic.published_at < cutoff))
            .order_by(Topic.published_at.asc().nullsfirst(), Topic.id.asc())
            .with_for_update(skip_locked=True)
            .first()
        )
    if not row:
        return None
    original_status = row.status
    claimed_at = datetime.now(timezone.utc)
    won = db.query(Topic).filter(Topic.id == row.id, Topic.status == original_status).update(
        {Topic.status: "claimed", Topic.claimed_at: claimed_at}, synchronize_session=False
    )
    db.commit()
    if not won:
        return None
    db.refresh(row)
    _remember_claim(db, row)
    return row


def claim_topic_batch(
    *,
    db: Session,
    agent_id: int,
    limit: int = 20,
) -> list[Topic]:
    """
    Claim a batch of newest topics (status=new) so the agent can "scan" across multiple RSS feeds
    before drafting a post.

    This uses row-level locks (skip_locked) to avoid collisions when multiple workers run.
    """
    recover_expired_topic_claims(db=db, agent_id=agent_id)
    q = db.query(Topic).filter(Topic.agent_id == agent_id)
    rows = (
        q.filter(Topic.status == "new")
        .order_by(Topic.published_at.desc().nullslast(), Topic.id.asc())
        .with_for_update(skip_locked=True)
        .limit(max(1, min(int(limit or 20), 60)))
        .all()
    )
    if not rows:
        return []
    claimed_at = datetime.now(timezone.utc)
    won_rows = []
    for row in rows:
        won = db.query(Topic).filter(Topic.id == row.id, Topic.status == "new").update(
            {Topic.status: "claimed", Topic.claimed_at: claimed_at}, synchronize_session=False
        )
        if won:
            won_rows.append(row)
    db.commit()
    for row in won_rows:
        db.refresh(row)
        _remember_claim(db, row)
    return won_rows


def release_topics(*, db: Session, topic_ids: list[int], status: str = "new") -> int:
    """
    Set status for a list of topics for reuse (typically claimed -> new on failure or unused bundle items).
    """
    ids = [int(x) for x in (topic_ids or []) if int(x) > 0]
    if not ids:
        return 0
    count = 0
    for topic_id in ids:
        query = _owned_topics_query(db, topic_id)
        if topic_id in db.info.get("topic_claims", {}):
            query = query.filter(Topic.status == "claimed")
        count += query.update({Topic.status: str(status), Topic.claimed_at: None}, synchronize_session=False)
    db.commit()
    for topic_id in ids:
        db.info.get("topic_claims", {}).pop(topic_id, None)
    return count


def mark_topics_used(*, db: Session, topic_ids: list[int]) -> int:
    ids = [int(x) for x in (topic_ids or []) if int(x) > 0]
    if not ids:
        return 0

    used_ids = []
    for topic_id in ids:
        changed = _owned_topics_query(db, topic_id).update(
            {Topic.status: "used", Topic.claimed_at: None}, synchronize_session=False
        )
        if changed:
            used_ids.append(topic_id)
    db.commit()
    rows = db.query(Topic).filter(Topic.id.in_(used_ids)).populate_existing().all()
    if not rows:
        return 0
    for row in rows:
        db.info.get("topic_claims", {}).pop(row.id, None)

    # Update per-agent cache (best-effort). We keep a rolling window of recent headlines.
    now = datetime.now(timezone.utc)
    by_agent: dict[int, list[Topic]] = {}
    for r in rows:
        by_agent.setdefault(int(r.agent_id), []).append(r)

    for agent_id, trows in by_agent.items():
        agent = db.get(Agent, agent_id)
        if not agent:
            continue
        days = int(getattr(agent, "recent_headlines_days", 10) or 10)
        days = max(1, min(days, 30))
        cutoff = now - timedelta(days=days)

        cur = agent.recent_headlines or []
        if not isinstance(cur, list):
            cur = []

        # Prune old entries and normalize shape.
        pruned: list[dict] = []
        seen: set[int] = set()
        for item in cur:
            if not isinstance(item, dict):
                continue
            try:
                tid = int(item.get("topic_id") or 0)
            except Exception:
                continue
            if tid <= 0 or tid in seen:
                continue
            used_at_raw = str(item.get("used_at") or "")
            try:
                used_at = datetime.fromisoformat(used_at_raw.replace("Z", "+00:00"))
            except Exception:
                used_at = None
            if used_at and used_at < cutoff:
                continue
            seen.add(tid)
            pruned.append(item)

        # Append/overwrite with newly used topics.
        for t in trows:
            if int(t.id) in seen:
                # Replace existing entry with a fresh used_at for "still relevant" linking.
                pruned = [x for x in pruned if int(x.get("topic_id") or 0) != int(t.id)]
            pruned.append(
                {
                    "topic_id": int(t.id),
                    "title": str(t.title or ""),
                    "url": str(t.url or "") if t.url else None,
                    "used_at": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                }
            )
            seen.add(int(t.id))

        # Keep most-recent first, cap size.
        def _used_at_key(x: dict) -> str:
            return str(x.get("used_at") or "")

        pruned.sort(key=_used_at_key, reverse=True)
        agent.recent_headlines = pruned[:80]
        db.commit()

    return len(rows)


def claim_and_bundle_latest(
    *,
    db: Session,
    agent_id: int,
    batch_limit: int = 20,
    max_selected: int = 4,
) -> ClaimedTopicBundle | None:
    """
    Claim a batch and return a small related bundle for drafting.

    We immediately release unused claimed topics back to 'new' so they aren't skipped.
    """
    claimed_new = claim_topic_batch(db=db, agent_id=agent_id, limit=batch_limit)
    if not claimed_new:
        return None

    # Load recent cache topics (status=used) so we can link new headlines with recent context.
    recent_rows: list[Topic] = []
    try:
        agent = db.get(Agent, agent_id)
        if agent:
            days = int(getattr(agent, "recent_headlines_days", 10) or 10)
            days = max(1, min(days, 30))
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)

            cache = agent.recent_headlines or []
            if isinstance(cache, list):
                ids: list[int] = []
                for item in cache:
                    if not isinstance(item, dict):
                        continue
                    try:
                        tid = int(item.get("topic_id") or 0)
                    except Exception:
                        continue
                    if tid > 0:
                        ids.append(tid)

                # Prune cache entries older than cutoff (based on used_at) and reflect it back onto agent.
                pruned: list[dict] = []
                for item in cache:
                    if not isinstance(item, dict):
                        continue
                    used_at_raw = str(item.get("used_at") or "")
                    try:
                        used_at = datetime.fromisoformat(used_at_raw.replace("Z", "+00:00"))
                    except Exception:
                        used_at = None
                    if used_at and used_at < cutoff:
                        continue
                    pruned.append(item)
                if pruned != cache:
                    agent.recent_headlines = pruned
                    db.commit()

                if ids:
                    recent_rows = (
                        db.query(Topic)
                        .filter(Topic.agent_id == agent_id)
                        .filter(Topic.id.in_(ids))
                        .filter(Topic.status == "used")
                        .order_by(Topic.published_at.desc().nullslast(), Topic.id.desc())
                        .limit(30)
                        .all()
                    )
    except Exception:
        recent_rows = []

    candidates = list(claimed_new) + list(recent_rows)
    bundle = build_bundle(candidates, max_selected=max_selected)

    selected_ids = [int(t.id) for t in (bundle.selected or [])]
    selected_id_set = set(selected_ids)
    claimed_new_ids = {int(t.id) for t in claimed_new}
    recent_ids = {int(t.id) for t in recent_rows}

    claimed_selected = [tid for tid in selected_ids if tid in claimed_new_ids]
    reused_selected = [tid for tid in selected_ids if tid in recent_ids]

    # Release only claimed-new items that weren't used by the bundle.
    release_ids = [tid for tid in claimed_new_ids if tid not in selected_id_set]
    release_topics(db=db, topic_ids=release_ids, status="new")

    return ClaimedTopicBundle(
        bundle_text=bundle.bundle_text,
        selected=list(bundle.selected or []),
        claimed_selected_ids=claimed_selected,
        reused_selected_ids=reused_selected,
    )
