from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api.router import api_router
from backend.api.routes.auth import router as auth_router
from backend.api.routes.health import router as health_router
from config.settings import settings
from backend.security.rate_limit import FixedWindowRateLimiter
from backend.db.migrate import run_migrations
import asyncio


@asynccontextmanager
async def _lifespan(_: FastAPI):
    from backend.security.production import validate_production
    validate_production()
    if settings.auto_migrate:
        run_migrations()
    task = None
    if settings.dev_background_ticks:
        from backend.dev.background import run_orchestrator_loop

        task = asyncio.create_task(run_orchestrator_loop())
    yield
    if task:
        task.cancel()


def create_app() -> FastAPI:
    app = FastAPI(title="Agentic AI Social Media Manager", version="0.1.0", lifespan=_lifespan)
    app.include_router(api_router)
    app.include_router(auth_router, prefix="/auth", tags=["auth"])
    app.include_router(health_router, tags=["health"])

    origins = [o.strip() for o in (settings.cors_allow_origins or "").split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    shared_limits = settings.environment.lower() not in {"local", "development", "test"} and not settings.celery_always_eager
    limit_store = settings.redis_url if shared_limits else None
    limiter = FixedWindowRateLimiter(max_per_minute=settings.rate_limit_per_minute, redis_url=limit_store)
    login_limiter = FixedWindowRateLimiter(max_per_minute=10, redis_url=limit_store)
    gateway_limiter = FixedWindowRateLimiter(max_per_minute=max(600, settings.rate_limit_per_minute), redis_url=limit_store)
    verification_limiter = FixedWindowRateLimiter(max_per_minute=8, redis_url=limit_store)

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next):
        client_host = request.client.host if request.client else "unknown"
        if request.url.path == "/health":
            return await call_next(request)
        from backend.security.gateway import verified_client
        identity = verified_client(request)
        if settings.proxy_shared_secret and identity is None:
            return JSONResponse({'detail': 'Verified gateway required'}, status_code=403)
        client_host = identity or client_host
        try:
            if not await asyncio.to_thread(gateway_limiter.allow, f"gateway:{client_host}"):
                return JSONResponse({"detail": "Too many requests from this gateway client"}, status_code=429)
            if request.url.path == "/auth/login" and not await asyncio.to_thread(login_limiter.allow, f"login:{client_host}"):
                return JSONResponse({"detail": "Too many sign-in attempts"}, status_code=429)
        except Exception:
            return JSONResponse({"detail": "Rate limit service unavailable"}, status_code=503)
        from backend.security.auth import request_token, require_user
        if request_token(request):
            try:
                user = await asyncio.to_thread(require_user, request)
                client_host = f'account:{user.id}'
            except HTTPException:
                pass
        # A global per-client bucket also bounds requests to arbitrary path IDs.
        try:
            if not await asyncio.to_thread(limiter.allow, f"global:{client_host}"):
                return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429)
            if request.method == 'POST' and (request.url.path == '/account/password' or request.url.path.startswith('/account/totp/')):
                if not await asyncio.to_thread(verification_limiter.allow, f"verify:{client_host}"):
                    return JSONResponse({'detail': 'Too many verification attempts. Try again shortly.'}, status_code=429)
        except Exception:
            return JSONResponse({"detail": "Rate limit service unavailable"}, status_code=503)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            # Bound both declared and chunked payloads before JSON/base64 decoding.
            max_bytes = 16 * 1024 * 1024
            chunks = []
            size = 0
            try:
                async with asyncio.timeout(30):
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > max_bytes:
                            return JSONResponse({"detail": "Request body exceeds 16 MiB"}, status_code=413)
                        chunks.append(chunk)
            except TimeoutError:
                return JSONResponse({'detail': 'Request upload timed out'}, status_code=408)
            request._body = b"".join(chunks)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        response.headers['Cache-Control'] = 'no-store'
        return response

    Path(settings.media_local_dir).mkdir(parents=True, exist_ok=True)
    return app


app = create_app()
