from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from backend.models.auth_session import AuthSession
from backend.models.user import User
from config.settings import settings

COOKIE_NAME = "agentic_session"
_ITERATIONS = 600_000


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 1024:
        raise ValueError("Password must contain 12 to 1024 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations, salt, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256" or not 100_000 <= int(iterations) <= 2_000_000 or len(password) > 1024:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt, validate=True), int(iterations))
        return hmac.compare_digest(actual, base64.b64decode(expected, validate=True))
    except (ValueError, TypeError):
        return False


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def request_token(request: Request) -> str | None:
    authorization = request.headers.get("authorization", "")
    if authorization.startswith("Bearer "):
        return authorization[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def check_origin(request: Request) -> None:
    """Reject cookie-authenticated cross-origin writes, including login CSRF."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site requests are not allowed")
    if not origin:
        return  # Non-browser API clients use bearer tokens or explicit cookies.
    allowed = {o.strip().rstrip("/") for o in settings.cors_allow_origins.split(",") if o.strip()}
    allowed.add(str(request.base_url).rstrip("/"))
    if origin.rstrip("/") not in allowed:
        raise HTTPException(403, "Origin is not allowed")


def require_user(request: Request) -> User:
    cached = getattr(request.state, "user", None)
    if cached is not None:
        return cached
    check_origin(request)
    token = request_token(request)
    if not token or len(token) > 256:
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": "Bearer"})
    from backend.db.session import SessionLocal

    with SessionLocal() as db:
        session = db.get(AuthSession, token_digest(token))
        now = datetime.now(timezone.utc)
        expiry = session.expires_at if session else None
        if expiry and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        user = db.get(User, session.user_id) if session and expiry and expiry > now else None
        if not user:
            raise HTTPException(401, "Session expired or invalid", headers={"WWW-Authenticate": "Bearer"})
        db.expunge(user)
    request.state.user = user
    return user


def require_admin(request: Request) -> User:
    user = require_user(request)
    if user.plan != "admin":
        raise HTTPException(403, "Administrator access required")
    return user
