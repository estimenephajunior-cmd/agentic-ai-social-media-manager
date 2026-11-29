from datetime import datetime, timezone
import secrets
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.db.session import get_db
from backend.models.user import User
from backend.models.auth_session import AuthSession
from backend.models.operations import GenerationUsage, SecurityEvent
from backend.security.auth import COOKIE_NAME, hash_password, verify_password, request_token, token_digest
from backend.security.crypto import encrypt_token
from backend.security.mfa import new_secret, check_code, recovery_hash
from config.settings import settings as app_settings

router = APIRouter()


def owner(db: Session) -> User:
    return db.get(User, db.info['tenant_id'])


def event(db, user, kind):
    db.add(SecurityEvent(user_id=user.id, event_type=kind))


class SettingsRequest(BaseModel):
    timezone: str = Field(max_length=64)
    daily_text_limit: int = Field(ge=0, le=10000)
    daily_image_limit: int = Field(ge=0, le=1000)


class VerifyRequest(BaseModel):
    password: str = Field(max_length=1024)
    code: str = Field(default='', max_length=64)


class PasswordRequest(VerifyRequest):
    new_password: str = Field(min_length=12, max_length=1024)


def verify(db, user, payload, *, mfa=True):
    if not verify_password(payload.password, user.password):
        raise HTTPException(403, 'Current password is incorrect')
    # Protect password and authenticator changes from concurrent requests.
    verified_password = user.password
    db.query(User).filter(User.id == user.id).update({User.password: User.password}, synchronize_session=False)
    db.refresh(user)
    if user.password != verified_password:
        raise HTTPException(409, 'Account credentials changed. Try again.')
    if mfa and user.totp_secret and not check_code(db, user, payload.code):
        raise HTTPException(403, 'An unused authenticator or recovery code is required')


@router.get('')
def settings(db: Session = Depends(get_db)):
    user = owner(db)
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(user.timezone)).date().isoformat()
    usage = {row.kind: row.count for row in db.query(GenerationUsage).filter_by(user_id=user.id, day=today)}
    return {
        'timezone': user.timezone,
        'daily_text_limit': user.daily_text_limit,
        'daily_image_limit': user.daily_image_limit,
        'daily_text_used': usage.get('text', 0),
        'daily_image_used': usage.get('image', 0),
        'totp_enabled': bool(user.totp_secret),
    }


@router.patch('')
def update_settings(payload: SettingsRequest, db: Session = Depends(get_db)):
    try:
        ZoneInfo(payload.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, 'Choose a valid IANA timezone') from None
    user = owner(db)
    for key, value in payload.model_dump().items():
        setattr(user, key, value)
    event(db, user, 'account_settings_updated')
    db.commit()
    return {'ok': True}


@router.post('/password')
def change_password(payload: PasswordRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    user = owner(db)
    verify(db, user, payload)
    user.password = hash_password(payload.new_password)
    current = token_digest(request_token(request) or '')
    session = db.get(AuthSession, current)
    if not session:
        raise HTTPException(401, 'The session has ended. Sign in again.')
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    remaining = int((expires_at - datetime.now(timezone.utc)).total_seconds())
    if remaining <= 0:
        raise HTTPException(401, 'The session has ended. Sign in again.')
    token = secrets.token_urlsafe(32)
    label = session.label
    db.query(AuthSession).delete(synchronize_session=False)
    db.add(AuthSession(token_hash=token_digest(token), user_id=user.id, expires_at=expires_at, label=label))
    event(db, user, 'password_changed')
    db.commit()
    secure = app_settings.auth_cookie_secure
    if secure is None:
        secure = app_settings.environment.lower() not in {'local', 'development', 'test'}
    response.set_cookie(key=COOKIE_NAME, value=token, max_age=remaining, httponly=True, secure=secure, samesite='lax', path='/')
    return {'ok': True}


@router.get('/sessions')
def sessions(request: Request, db: Session = Depends(get_db)):
    current = token_digest(request_token(request) or '')
    rows = db.query(AuthSession).filter(AuthSession.expires_at > datetime.now(timezone.utc)).order_by(AuthSession.created_at.desc()).all()
    return {'items': [{'id': row.token_hash, 'label': row.label, 'created_at': row.created_at, 'expires_at': row.expires_at, 'current': row.token_hash == current} for row in rows]}


@router.delete('/sessions/{session_id}')
def revoke(session_id: str, db: Session = Depends(get_db)):
    row = db.get(AuthSession, session_id)
    if not row:
        raise HTTPException(404, 'Session not found')
    db.delete(row)
    event(db, owner(db), 'session_revoked')
    db.commit()
    return {'ok': True}


@router.post('/totp/setup')
def setup_totp(payload: VerifyRequest, db: Session = Depends(get_db)):
    user = owner(db)
    verify(db, user, payload)
    if user.totp_secret:
        raise HTTPException(409, 'Disable the current authenticator before replacing it')
    secret = new_secret()
    user.totp_pending_secret = encrypt_token(secret)
    event(db, user, 'totp_setup_started')
    db.commit()
    return {'secret': secret, 'uri': f'otpauth://totp/{quote("Social Manager:" + user.email)}?secret={secret}&issuer=Social%20Manager&digits=6&period=30'}


@router.post('/totp/confirm')
def confirm_totp(payload: VerifyRequest, request: Request, db: Session = Depends(get_db)):
    user = owner(db)
    verify(db, user, payload, mfa=False)
    if user.totp_secret or not check_code(db, user, payload.code, pending=True):
        raise HTTPException(403, 'Authenticator setup code is invalid or already used')
    codes = [secrets.token_hex(8).upper() for _ in range(10)]
    user.totp_secret = user.totp_pending_secret
    user.totp_pending_secret = None
    user.recovery_code_hashes = [recovery_hash(code) for code in codes]
    current = token_digest(request_token(request) or '')
    db.query(AuthSession).filter(AuthSession.token_hash != current).delete(synchronize_session=False)
    event(db, user, 'totp_enabled')
    db.commit()
    return {'recovery_codes': codes}


@router.post('/totp/disable')
def disable_totp(payload: VerifyRequest, db: Session = Depends(get_db)):
    user = owner(db)
    verify(db, user, payload)
    user.totp_secret = user.totp_pending_secret = user.totp_last_counter = None
    user.recovery_code_hashes = []
    event(db, user, 'totp_disabled')
    db.commit()
    return {'ok': True}


@router.get('/security-events')
def events(db: Session = Depends(get_db)):
    return {'items': [{'id': x.id, 'event_type': x.event_type, 'created_at': x.created_at} for x in db.query(SecurityEvent).order_by(SecurityEvent.id.desc()).limit(100)]}
