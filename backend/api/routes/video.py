from __future__ import annotations

import uuid
import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.models.agent import Agent

from backend.api.schemas.video import (
    VideoUnderstandRequest,
    VideoUnderstandResponse,
    VeoDownloadAndStoreRequest,
    VeoDownloadAndStoreResponse,
    VeoGenerateRequest,
    VeoGenerateResponse,
    VeoOperationStatusResponse,
    VeoWaitRequest,
)
from backend.db.session import get_db
from backend.media_engine.storage.local import LocalMediaStorage
from backend.media_engine.storage.s3 import build_s3_storage_from_settings
from backend.models.media_asset import MediaAsset
from backend.video_engine.gemini_video import GeminiVideoClient, GeminiVideoConfig
from backend.video_engine.veo import VeoClient, VeoConfig, build_veo_media_obj, extract_video_uris_from_operation
from config.settings import settings

router = APIRouter()


_SYSTEM_INSTRUCTIONS_VIDEO = (
    "You are a careful multimodal assistant. "
    "Follow the user instruction exactly. "
    "If the user requests JSON, output JSON only with no markdown fences."
)


def _storage():
    if (settings.media_storage or "local").lower() == "s3":
        return build_s3_storage_from_settings()
    return LocalMediaStorage()


def _gemini_video_client() -> GeminiVideoClient:
    if not settings.gemini_api_key:
        raise RuntimeError("Gemini not configured (set GEMINI_API_KEY)")
    model = (getattr(settings, "gemini_video_model", None) or settings.gemini_text_model or "gemini-3-flash-preview").strip()
    return GeminiVideoClient(GeminiVideoConfig(api_key=settings.gemini_api_key, model=model))


@router.post("/understand", response_model=VideoUnderstandResponse)
def understand_video(payload: VideoUnderstandRequest) -> VideoUnderstandResponse:
    try:
        txt = _gemini_video_client().understand_video(
            prompt=payload.prompt,
            video_url=payload.video_url,
            video_b64=payload.video_b64,
            video_file_uri=payload.video_file_uri,
            mime_type=payload.mime_type,
            system_instruction=payload.system_instruction or _SYSTEM_INSTRUCTIONS_VIDEO,
            response_mime_type=payload.response_mime_type,
            prefer_file_api=bool(payload.prefer_file_api),
        )
        return VideoUnderstandResponse(text=txt.strip(), raw_text=txt)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Video understanding failed: {e}")


def _veo_client(model_override: str | None) -> VeoClient:
    if not settings.gemini_api_key:
        raise RuntimeError("Gemini not configured (set GEMINI_API_KEY)")
    model = (model_override or getattr(settings, "gemini_veo_model", None) or "veo-3.1-generate-preview").strip()
    return VeoClient(VeoConfig(api_key=settings.gemini_api_key, model=model))


@router.post("/veo/generate", response_model=VeoGenerateResponse)
def veo_generate(payload: VeoGenerateRequest) -> VeoGenerateResponse:
    try:
        client = _veo_client(payload.model)

        resolved_reference_images = None
        if payload.reference_images:
            resolved_reference_images = []
            for r in payload.reference_images[:3]:
                img = r.image
                img_obj = build_veo_media_obj(
                    api_key=settings.gemini_api_key or "",
                    url=img.url,
                    b64=img.b64,
                    file_uri=img.file_uri,
                    mime_type=img.mime_type,
                    expected_prefix="image/",
                    display_name="veo_reference_image",
                    prefer_file_api=bool(payload.prefer_file_api),
                )
                resolved_reference_images.append({"image": img_obj, "referenceType": r.reference_type})

        op = client.start_generation(
            prompt=payload.prompt,
            aspect_ratio=payload.aspect_ratio,
            resolution=payload.resolution,
            duration_seconds=payload.duration_seconds,
            seed=payload.seed,
            person_generation=payload.person_generation,
            image_url=payload.image.url if payload.image else None,
            image_b64=payload.image.b64 if payload.image else None,
            image_file_uri=payload.image.file_uri if payload.image else None,
            image_mime_type=payload.image.mime_type if payload.image else None,
            last_frame_url=payload.last_frame.url if payload.last_frame else None,
            last_frame_b64=payload.last_frame.b64 if payload.last_frame else None,
            last_frame_file_uri=payload.last_frame.file_uri if payload.last_frame else None,
            last_frame_mime_type=payload.last_frame.mime_type if payload.last_frame else None,
            reference_images=resolved_reference_images,
            video_url=payload.video.url if payload.video else None,
            video_b64=payload.video.b64 if payload.video else None,
            video_file_uri=payload.video.file_uri if payload.video else None,
            video_mime_type=payload.video.mime_type if payload.video else None,
            prefer_file_api=bool(payload.prefer_file_api),
        )
        op_name = str(op.get("name") or "").strip()
        return VeoGenerateResponse(operation_name=op_name, done=bool(op.get("done") or False), raw_operation=op)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Veo generation start failed: {e}")


@router.get("/veo/operations/{operation_name:path}", response_model=VeoOperationStatusResponse)
def veo_operation_status(operation_name: str) -> VeoOperationStatusResponse:
    try:
        op = _veo_client(None).get_operation(operation_name=operation_name)
        done = bool(op.get("done") or False)
        uris = extract_video_uris_from_operation(op) if done else []
        return VeoOperationStatusResponse(operation_name=operation_name, done=done, video_uris=uris, raw_operation=op)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Veo operation status failed: {e}")


@router.post("/veo/wait", response_model=VeoOperationStatusResponse)
def veo_wait(payload: VeoWaitRequest) -> VeoOperationStatusResponse:
    """
    Blocking helper for local/dev.
    Prefer polling the operation endpoint from the frontend for production use.
    """
    try:
        op_name = (payload.operation_name or "").strip()
        if not op_name:
            raise RuntimeError("operation_name is required")

        deadline = time.time() + max(1, int(payload.max_wait_seconds))
        poll_s = max(1, int(payload.poll_interval_seconds))

        client = _veo_client(None)
        last = None
        while time.time() < deadline:
            last = client.get_operation(operation_name=op_name)
            if bool(last.get("done") or False):
                uris = extract_video_uris_from_operation(last)
                return VeoOperationStatusResponse(operation_name=op_name, done=True, video_uris=uris, raw_operation=last)
            time.sleep(poll_s)

        # Timed out: return last-known status.
        last = last or client.get_operation(operation_name=op_name)
        return VeoOperationStatusResponse(
            operation_name=op_name,
            done=bool(last.get("done") or False),
            video_uris=extract_video_uris_from_operation(last) if bool(last.get("done") or False) else [],
            raw_operation=last,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Veo wait failed: {e}")


@router.post("/veo/download-and-store", response_model=VeoDownloadAndStoreResponse)
def veo_download_and_store(payload: VeoDownloadAndStoreRequest, db: Session = Depends(get_db)) -> VeoDownloadAndStoreResponse:
    if payload.agent_id is not None and not db.get(Agent, payload.agent_id):
        raise HTTPException(404, "Agent not found")
    try:
        if bool(payload.video_uri) == bool(payload.operation_name):
            raise RuntimeError("Provide exactly one of video_uri or operation_name")

        video_uri = payload.video_uri
        if payload.operation_name:
            op = _veo_client(None).get_operation(operation_name=payload.operation_name)
            uris = extract_video_uris_from_operation(op)
            if not uris:
                raise RuntimeError("Operation has no downloadable video uri yet")
            video_uri = uris[0]

        assert video_uri is not None
        video_bytes = _veo_client(None).download_video(video_uri=video_uri)

        st = _storage()
        # Store with or without DB row.
        asset_id = None
        if payload.agent_id is not None:
            try:
                asset = MediaAsset(
                    agent_id=int(payload.agent_id),
                    kind="video",
                    provider="veo",
                    prompt="Veo generated video",
                    storage_url=None,
                )
                db.add(asset)
                db.commit()
                db.refresh(asset)
                asset_id = asset.id
                key = f"agent_{payload.agent_id}/video/{asset.id}.mp4"
                url = st.put_bytes(key=key, data=video_bytes, content_type="video/mp4")
                asset.storage_url = url
                db.commit()
            finally:
                db.close()
        else:
            key = f"user_{db.info['tenant_id']}/misc/veo/{uuid.uuid4().hex}.mp4"
            url = st.put_bytes(key=key, data=video_bytes, content_type="video/mp4")

        return VeoDownloadAndStoreResponse(asset_id=asset_id, url=url, bytes_len=len(video_bytes), video_uri=video_uri)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Veo download/store failed: {e}")
