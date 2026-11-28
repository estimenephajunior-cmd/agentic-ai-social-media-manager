from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.db.session import get_db
from backend.models.agent import Agent
from backend.media_engine.engine import MediaGenerationEngine
from backend.media_engine.models import MediaAssetBatchResponse, MediaAssetResponse, MediaGenerateRequest

router = APIRouter()


@router.post("/generate", response_model=MediaAssetResponse)
def generate_media(payload: MediaGenerateRequest, db: Session = Depends(get_db)) -> MediaAssetResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    engine = MediaGenerationEngine()
    try:
        return engine.generate(payload)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/generate-many", response_model=MediaAssetBatchResponse)
def generate_media_many(payload: MediaGenerateRequest, db: Session = Depends(get_db)) -> MediaAssetBatchResponse:
    agent = db.get(Agent, payload.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    engine = MediaGenerationEngine()
    try:
        items = engine.generate_many(payload)
        return MediaAssetBatchResponse(items=items)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
