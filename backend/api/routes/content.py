from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.content import ContentGenerateRequest, ContentGenerateResponse
from backend.content_engine.engine import ContentGenerationEngine
from backend.content_engine.models import ContentRequest
from backend.db.session import get_db
from backend.models.agent import Agent

router = APIRouter()


@router.post("/generate", response_model=ContentGenerateResponse)
def generate_content(payload: ContentGenerateRequest, db: Session = Depends(get_db)) -> ContentGenerateResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    engine = ContentGenerationEngine()
    req = ContentRequest(
        agent_id=payload.agent_id,
        platform=payload.platform,
        content_type=payload.content_type,
        spec=payload.spec,
        max_chars=payload.max_chars,
    )
    try:
        res = engine.generate(agent=agent, req=req)
        return ContentGenerateResponse(**res.model_dump())
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        # Keep message concise; callers need actionable failure info.
        raise HTTPException(status_code=500, detail=f"Content generation failed: {e}")
