from __future__ import annotations

import base64
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.models.agent import Agent

from backend.api.schemas.stability import (
    AsyncResultStatusResponse,
    RemoveBackgroundRequest,
    RemoveBackgroundResponse,
    ReplaceBgRelightDownloadAndStoreRequest,
    ReplaceBgRelightDownloadAndStoreResponse,
    ReplaceBgRelightStartRequest,
    ReplaceBgRelightStartResponse,
)
from backend.db.session import get_db
from backend.media_engine.providers.stability_v2beta import (
    StabilityV2BetaConfig,
    StabilityV2BetaProvider,
    resolve_required_image,
)
from backend.media_engine.storage.local import LocalMediaStorage
from backend.media_engine.storage.s3 import build_s3_storage_from_settings
from backend.models.media_asset import MediaAsset
from config.settings import settings

router = APIRouter()


def _storage():
    if (settings.media_storage or "local").lower() == "s3":
        return build_s3_storage_from_settings()
    return LocalMediaStorage()


def _stability() -> StabilityV2BetaProvider:
    if not getattr(settings, "stability_api_key", None):
        raise RuntimeError("Stability not configured (set STABILITY_API_KEY).")
    return StabilityV2BetaProvider(
        StabilityV2BetaConfig(
            api_key=str(getattr(settings, "stability_api_key") or ""),
            client_id=getattr(settings, "stability_client_id", None),
            client_user_id=getattr(settings, "stability_client_user_id", None),
            client_version=getattr(settings, "stability_client_version", None),
        )
    )


def _ct(output_format: str) -> str:
    f = (output_format or "png").lower().strip()
    if f == "webp":
        return "image/webp"
    return "image/png"


@router.post("/remove-background", response_model=RemoveBackgroundResponse)
def remove_background(payload: RemoveBackgroundRequest, db: Session = Depends(get_db)) -> RemoveBackgroundResponse:
    if payload.agent_id is not None and not db.get(Agent, payload.agent_id):
        raise HTTPException(404, "Agent not found")
    try:
        inp = payload.input
        img = resolve_required_image(
            image_url=inp.image_url,
            image_b64=inp.image_b64,
            mime_type=inp.mime_type,
            field_name="input.image_url or input.image_b64",
        )
        out_fmt = (payload.output_format or "png").lower().strip()
        if out_fmt not in {"png", "webp"}:
            raise RuntimeError("output_format must be png or webp")

        out_bytes = _stability().remove_background(image=img, output_format=out_fmt)
        content_type = _ct(out_fmt)

        st = _storage()
        asset_id = None
        if payload.agent_id is not None:
            try:
                asset = MediaAsset(
                    agent_id=int(payload.agent_id),
                    kind="remove_background",
                    provider="stability",
                    prompt="stability remove-background",
                    storage_url=None,
                )
                db.add(asset)
                db.commit()
                db.refresh(asset)
                asset_id = asset.id
                key = f"agent_{payload.agent_id}/edits/remove_background/{asset.id}.{out_fmt}"
                url = st.put_bytes(key=key, data=out_bytes, content_type=content_type)
                asset.storage_url = url
                db.commit()
            finally:
                db.close()
        else:
            key = f"user_{db.info['tenant_id']}/misc/stability/remove_background/{uuid.uuid4().hex}.{out_fmt}"
            url = st.put_bytes(key=key, data=out_bytes, content_type=content_type)

        b64_img = base64.b64encode(out_bytes).decode("ascii") if payload.return_b64 else None
        return RemoveBackgroundResponse(
            asset_id=asset_id,
            url=url,
            content_type=content_type,
            bytes_len=len(out_bytes),
            b64_image=b64_img,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Remove background failed: {e}")


@router.post("/replace-background-and-relight/start", response_model=ReplaceBgRelightStartResponse)
def replace_bg_relight_start(payload: ReplaceBgRelightStartRequest) -> ReplaceBgRelightStartResponse:
    try:
        subj = payload.subject_image
        subject_image = resolve_required_image(
            image_url=subj.image_url,
            image_b64=subj.image_b64,
            mime_type=subj.mime_type,
            field_name="subject_image",
        )

        bg_ref = None
        if payload.background_reference is not None:
            b = payload.background_reference
            bg_ref = resolve_required_image(
                image_url=b.image_url,
                image_b64=b.image_b64,
                mime_type=b.mime_type,
                field_name="background_reference",
            )

        light_ref = None
        if payload.light_reference is not None:
            b = payload.light_reference
            light_ref = resolve_required_image(
                image_url=b.image_url,
                image_b64=b.image_b64,
                mime_type=b.mime_type,
                field_name="light_reference",
            )

        # Must provide at least one of background_prompt or background_reference.
        if not (payload.background_prompt and payload.background_prompt.strip()) and bg_ref is None:
            raise RuntimeError("Provide background_prompt and/or background_reference")

        # light_source_strength requires either light_reference or light_source_direction.
        if payload.light_source_strength is not None and not (light_ref is not None or payload.light_source_direction):
            raise RuntimeError("light_source_strength requires light_reference or light_source_direction")

        out_fmt = (payload.output_format or "png").lower().strip()
        if out_fmt not in {"png", "webp"}:
            raise RuntimeError("output_format must be png or webp")

        job_id = _stability().replace_background_and_relight_start(
            subject_image=subject_image,
            background_prompt=payload.background_prompt,
            background_reference=bg_ref,
            light_reference=light_ref,
            light_source_direction=payload.light_source_direction,
            light_source_strength=payload.light_source_strength,
            foreground_prompt=payload.foreground_prompt,
            negative_prompt=payload.negative_prompt,
            preserve_original_subject=payload.preserve_original_subject,
            original_background_depth=payload.original_background_depth,
            keep_original_background=payload.keep_original_background,
            seed=payload.seed,
            output_format=out_fmt,
        )
        return ReplaceBgRelightStartResponse(job_id=job_id)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Replace background and relight start failed: {e}")


@router.get("/results/{job_id}", response_model=AsyncResultStatusResponse)
def stability_results(job_id: str, output_format: str = "png") -> AsyncResultStatusResponse:
    try:
        out_fmt = (output_format or "png").lower().strip()
        res = _stability().fetch_async_result(job_id=job_id, output_format=out_fmt)
        return AsyncResultStatusResponse(job_id=job_id, status=str(res.get("status") or "unknown"), endpoint_used=res.get("endpoint_used"))
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Fetch async results failed: {e}")


@router.post("/replace-background-and-relight/download-and-store", response_model=ReplaceBgRelightDownloadAndStoreResponse)
def replace_bg_relight_download_and_store(
    payload: ReplaceBgRelightDownloadAndStoreRequest,
    db: Session = Depends(get_db),
) -> ReplaceBgRelightDownloadAndStoreResponse:
    if payload.agent_id is not None and not db.get(Agent, payload.agent_id):
        raise HTTPException(404, "Agent not found")
    try:
        out_fmt = (payload.output_format or "png").lower().strip()
        if out_fmt not in {"png", "webp"}:
            raise RuntimeError("output_format must be png or webp")

        res = _stability().fetch_async_result(job_id=payload.job_id, output_format=out_fmt)
        if str(res.get("status")) != "succeeded":
            raise RuntimeError("Result not ready yet (status is not succeeded)")

        out_bytes = res.get("bytes")
        if not isinstance(out_bytes, (bytes, bytearray)):
            raise RuntimeError("Missing result bytes")
        out_bytes = bytes(out_bytes)
        content_type = str(res.get("content_type") or _ct(out_fmt))

        st = _storage()
        asset_id = None
        if payload.agent_id is not None:
            try:
                asset = MediaAsset(
                    agent_id=int(payload.agent_id),
                    kind="replace_background_and_relight",
                    provider="stability",
                    prompt="stability replace-background-and-relight",
                    storage_url=None,
                )
                db.add(asset)
                db.commit()
                db.refresh(asset)
                asset_id = asset.id
                key = f"agent_{payload.agent_id}/edits/replace_background_and_relight/{asset.id}.{out_fmt}"
                url = st.put_bytes(key=key, data=out_bytes, content_type=content_type)
                asset.storage_url = url
                db.commit()
            finally:
                db.close()
        else:
            key = f"user_{db.info['tenant_id']}/misc/stability/replace_background_and_relight/{uuid.uuid4().hex}.{out_fmt}"
            url = st.put_bytes(key=key, data=out_bytes, content_type=content_type)

        b64_img = base64.b64encode(out_bytes).decode("ascii") if payload.return_b64 else None
        return ReplaceBgRelightDownloadAndStoreResponse(
            asset_id=asset_id,
            url=url,
            content_type=content_type,
            bytes_len=len(out_bytes),
            b64_image=b64_img,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Replace background and relight download/store failed: {e}")
