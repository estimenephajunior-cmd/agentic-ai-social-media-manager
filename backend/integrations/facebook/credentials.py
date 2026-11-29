"""Persist confirmed credential rejections without storing provider error data."""
from datetime import datetime, timezone
import logging

from backend.models.page import Page

logger = logging.getLogger(__name__)


def record_credential_issue(page_id: int, encrypted_token: str) -> None:
    from backend.db.session import SessionLocal

    try:
        with SessionLocal() as db:
            db.query(Page).filter(
                Page.id == page_id,
                Page.access_token == encrypted_token,
                Page.credential_issue_at.is_(None),
            ).update({Page.credential_issue_at: datetime.now(timezone.utc)}, synchronize_session=False)
            db.commit()
    except Exception:
        logger.warning("Could not persist Facebook credential health for Page %s", page_id)
