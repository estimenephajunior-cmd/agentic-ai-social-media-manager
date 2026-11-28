from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.api.schemas.image import ImageGenerateRequest, ImageGenerateResponse
from backend.content_engine.image_engine import ImageGenerationEngine

router = APIRouter()


@router.post("/generate", response_model=ImageGenerateResponse)
def generate_image(payload: ImageGenerateRequest) -> ImageGenerateResponse:
    engine = ImageGenerationEngine()
    try:
        img = engine.generate(prompt=payload.prompt, size=payload.size)
        return ImageGenerateResponse(provider=img.provider, model=img.model, prompt=img.prompt, b64_png=img.b64_png, url=img.url)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))

