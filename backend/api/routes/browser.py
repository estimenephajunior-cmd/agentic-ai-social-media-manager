from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.browser import BrowserCaptureRequest, BrowserCaptureResponse
from backend.browser_automation.playwright_capture import capture_screenshot
from backend.db.session import get_db
from backend.models.agent import Agent
from backend.models.media_asset import MediaAsset

router = APIRouter()


@router.post("/capture", response_model=BrowserCaptureResponse)
def capture(payload: BrowserCaptureRequest, db: Session = Depends(get_db)) -> BrowserCaptureResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    try:
        r = capture_screenshot(
            url=payload.url,
            agent_id=payload.agent_id,
            full_page=payload.full_page,
            wait_ms=payload.wait_ms,
            viewport_width=payload.viewport_width,
            viewport_height=payload.viewport_height,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Capture failed: {e}")

    asset = MediaAsset(agent_id=payload.agent_id, kind="screenshot", provider="playwright", prompt=payload.url, storage_url=r.url)
    db.add(asset)
    db.commit()

    return BrowserCaptureResponse(agent_id=payload.agent_id, url=payload.url, media_url=r.url, rel_path=r.rel_path)

