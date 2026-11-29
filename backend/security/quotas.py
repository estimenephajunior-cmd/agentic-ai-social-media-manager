"""Reserve quota before paid work, including scheduled automation.

Reservations count attempts because a timed-out provider may still charge.
The account row serializes reservations across worker and API processes.
"""
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
from zoneinfo import ZoneInfo
from fastapi import Depends, HTTPException, Request
from backend.models.user import User
from backend.models.operations import GenerationUsage, GenerationLease
from config.settings import settings
from backend.security.auth import require_user


@contextmanager
def generation_slot(user_id: int):
    from backend.db.session import SessionLocal
    with SessionLocal() as db:
        db.query(User).filter(User.id == user_id).update({User.daily_text_limit: User.daily_text_limit}, synchronize_session=False)
        now = datetime.now(timezone.utc)
        db.query(GenerationLease).filter(GenerationLease.user_id == user_id, GenerationLease.expires_at <= now).delete(synchronize_session=False)
        active = db.query(GenerationLease).filter(GenerationLease.user_id == user_id, GenerationLease.expires_at > now).count()
        if active >= max(1, settings.generation_concurrency):
            raise HTTPException(429, 'Generation is busy; wait for your current operations to finish')
        lease = GenerationLease(user_id=user_id, expires_at=now + timedelta(minutes=12))
        db.add(lease)
        db.commit()
        lease_id = lease.id
    try:
        yield
    finally:
        with SessionLocal() as db:
            db.query(GenerationLease).filter(GenerationLease.id == lease_id).delete(synchronize_session=False)
            db.commit()


def reserve_generation(user_id: int, kind: str, amount: int = 1) -> None:
    from backend.db.session import SessionLocal
    if kind not in {'text', 'image'} or not 1 <= amount <= 100:
        raise ValueError('Invalid generation reservation')
    with SessionLocal() as db:
        db.query(User).filter(User.id == user_id).update({User.daily_text_limit: User.daily_text_limit}, synchronize_session=False)
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(404, 'Generation account not found')
        day = datetime.now(timezone.utc).astimezone(ZoneInfo(user.timezone)).date().isoformat()
        row = db.query(GenerationUsage).filter_by(user_id=user_id, day=day, kind=kind).first()
        limit = user.daily_text_limit if kind == 'text' else user.daily_image_limit
        if (row.count if row else 0) + amount > limit:
            raise HTTPException(429, f'Daily {kind} generation quota exhausted; resets at midnight in {user.timezone}')
        if row:
            row.count += amount
        else:
            db.add(GenerationUsage(user_id=user_id, day=day, kind=kind, count=amount))
        db.commit()


def guard_legacy_generation(request: Request, user: User = Depends(require_user)):
    """Protect synchronous clients that have not switched to /jobs yet."""
    if request.method != 'POST':
        yield
        return
    path = request.url.path
    kind = None
    if path.startswith('/vision/') or path == '/video/understand':
        kind = 'text'
    elif path in {'/images/generate', '/video/veo/generate', '/stability/remove-background', '/stability/replace-background-and-relight/start'}:
        kind = 'image'
    with generation_slot(user.id):
        if kind:
            reserve_generation(user.id, kind)
        yield
