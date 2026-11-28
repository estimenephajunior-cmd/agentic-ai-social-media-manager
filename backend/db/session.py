from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from fastapi import Request

from config.settings import settings


db_url = settings.database_url
connect_args = {}
if db_url.startswith("sqlite"):
    # Allow SQLite usage in local no-docker dev mode (uvicorn reload uses threads).
    connect_args = {"check_same_thread": False}

engine = create_engine(db_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, class_=Session)


def get_db(request: Request) -> Generator[Session, None, None]:
    from backend.security.auth import require_user
    from backend.security.tenant import scope_session

    user = require_user(request)
    db = SessionLocal()
    scope_session(db, user.id)
    try:
        yield db
    finally:
        db.close()
