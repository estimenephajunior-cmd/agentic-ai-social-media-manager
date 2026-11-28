from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.api.schemas.vision import (
    CaptionImageRequest,
    CaptionImageResponse,
    ObjectDetectRequest,
    ObjectDetectResponse,
    SegmentationRequest,
    SegmentationResponse,
)
from backend.vision.gemini_vision import GeminiVisionClient, GeminiVisionConfig, resolve_image_input
from config.settings import settings

router = APIRouter()


_SYSTEM_INSTRUCTIONS = (
    "You are a precise computer vision assistant. "
    "Follow the user prompt exactly. "
    "If the prompt requests JSON, output JSON only with no markdown fences."
)


def _client() -> GeminiVisionClient:
    if not settings.gemini_api_key:
        raise RuntimeError("Gemini not configured (set GEMINI_API_KEY)")
    return GeminiVisionClient(
        GeminiVisionConfig(api_key=settings.gemini_api_key, model=(settings.gemini_vision_model or settings.gemini_text_model))
    )


@router.post("/caption", response_model=CaptionImageResponse)
def caption(payload: CaptionImageRequest) -> CaptionImageResponse:
    try:
        image_bytes, mime = resolve_image_input(
            image_url=payload.image_url, image_b64=payload.image_b64, mime_type=payload.mime_type
        )
        txt = _client().generate_text_from_image(
            image_bytes=image_bytes,
            mime_type=mime,
            prompt=payload.prompt,
            system_instruction=_SYSTEM_INSTRUCTIONS,
            response_mime_type="text/plain",
        )
        return CaptionImageResponse(caption=txt.strip(), raw_text=txt)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Vision caption failed: {e}")


@router.post("/object-detect", response_model=ObjectDetectResponse)
def object_detect(payload: ObjectDetectRequest) -> ObjectDetectResponse:
    try:
        image_bytes, mime = resolve_image_input(
            image_url=payload.image_url, image_b64=payload.image_b64, mime_type=payload.mime_type
        )
        data = _client().generate_json_from_image(
            image_bytes=image_bytes,
            mime_type=mime,
            prompt=payload.prompt,
            system_instruction=_SYSTEM_INSTRUCTIONS,
        )
        if not isinstance(data, list):
            raise RuntimeError("Gemini returned non-list JSON for object detection")
        # Validate minimally; FastAPI response model will enforce shape.
        items = []
        for x in data[:100]:
            if not isinstance(x, dict):
                continue
            label = str(x.get("label") or "").strip()
            box = x.get("box_2d")
            if not label or not isinstance(box, list) or len(box) != 4:
                continue
            items.append({"label": label, "box_2d": [int(v) for v in box]})
        return ObjectDetectResponse(items=items)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Vision object detection failed: {e}")


@router.post("/segment", response_model=SegmentationResponse)
def segment(payload: SegmentationRequest) -> SegmentationResponse:
    try:
        image_bytes, mime = resolve_image_input(
            image_url=payload.image_url, image_b64=payload.image_b64, mime_type=payload.mime_type
        )
        data = _client().generate_json_from_image(
            image_bytes=image_bytes,
            mime_type=mime,
            prompt=payload.prompt,
            system_instruction=_SYSTEM_INSTRUCTIONS,
        )
        if not isinstance(data, list):
            raise RuntimeError("Gemini returned non-list JSON for segmentation")
        items = []
        for x in data[:50]:
            if not isinstance(x, dict):
                continue
            label = str(x.get("label") or "").strip()
            box = x.get("box_2d")
            mask = x.get("mask")
            if not label or not isinstance(box, list) or len(box) != 4 or not isinstance(mask, str):
                continue
            items.append({"label": label, "box_2d": [int(v) for v in box], "mask": mask})
        return SegmentationResponse(items=items)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Vision segmentation failed: {e}")
