from __future__ import annotations

"""Task heartbeat storage shared by API and workers through Redis.

Eager/local development uses process-local state without requiring a broker.
Redis failures are logged and retain a local fallback for diagnostics.
"""

from datetime import datetime, timezone
import json
import logging
from threading import Lock
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)
_KEY = "agentic:task-heartbeats:v1"
_lock = Lock()
_state: dict[str, dict[str, Any]] = {}
_PERIODIC_TASKS = {
    "orchestrator.tick",
    "jobs.recover",
    "post_scheduler_worker.tick",
    "scheduler.tick",
    "comment_monitor_worker.tick",
    "analytics_collector_worker.tick",
}


def _record_periodic_pulse(name: str, stamp: datetime) -> None:
    if name not in _PERIODIC_TASKS or settings.celery_always_eager:
        return
    from sqlalchemy import DateTime, bindparam, text
    from backend.db.session import SessionLocal

    try:
        with SessionLocal() as db:
            db.execute(text("""
                INSERT INTO worker_pulses (name, seen_at) VALUES (:name, :stamp)
                ON CONFLICT (name) DO UPDATE SET seen_at = excluded.seen_at
                WHERE worker_pulses.seen_at < excluded.seen_at
            """).bindparams(bindparam("stamp", type_=DateTime(timezone=True))), {"name": name, "stamp": stamp})
            db.commit()
    except Exception:
        logger.warning("Unable to persist periodic worker heartbeat", exc_info=False)


def _redis():
    if settings.celery_always_eager:
        return None
    from redis import Redis
    return Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1, decode_responses=True)


def _write(name: str, updates: dict[str, Any]) -> None:
    client = None
    try:
        client = _redis()
        previous = client.hget(_KEY, name) if client is not None else None
        with _lock:
            row = json.loads(previous) if previous else dict(_state.get(name, {}))
            row.update(updates)
            _state[name] = row
        if client is not None:
            with client.pipeline() as pipeline:
                pipeline.hset(_KEY, name, json.dumps(row, default=str))
                pipeline.expire(_KEY, 86400)
                pipeline.execute()
    except Exception:
        with _lock:
            _state.setdefault(name, {}).update(updates)
        logger.warning("Unable to persist task heartbeat to shared storage", exc_info=False)
    finally:
        if client is not None:
            client.close()


def mark_start(name: str, *, meta: dict[str, Any] | None = None) -> None:
    stamp = datetime.now(timezone.utc)
    _write(name, {"last_start": stamp.isoformat(), "last_meta": meta or {}})
    _record_periodic_pulse(name, stamp)


def mark_finish(name: str, *, ok: bool, error: str | None = None, meta: dict[str, Any] | None = None) -> None:
    stamp = datetime.now(timezone.utc)
    updates: dict[str, Any] = {
        "last_finish": stamp.isoformat(),
        "last_ok": bool(ok),
        "last_error": error,
    }
    if meta is not None:
        updates["last_meta"] = meta
    _write(name, updates)
    _record_periodic_pulse(name, stamp)


def snapshot() -> dict[str, dict[str, Any]]:
    client = None
    try:
        client = _redis()
        if client is not None:
            return {name: json.loads(value) for name, value in client.hgetall(_KEY).items()}
    except Exception:
        logger.warning("Unable to read shared task heartbeats", exc_info=False)
    finally:
        if client is not None:
            client.close()
    with _lock:
        return {name: dict(row) for name, row in _state.items()}
