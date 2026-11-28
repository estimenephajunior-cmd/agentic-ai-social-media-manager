from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests
import re

from backend.security.http import safe_get

from backend.video_engine.gemini_files import download_http_bytes, guess_mime_type_from_url, to_base64, upload_bytes_resumable


@dataclass(frozen=True)
class VeoConfig:
    api_key: str
    model: str
    # For safety, cap server-side fetches.
    fetch_max_bytes: int = 200 * 1024 * 1024


def _ensure_api_key(api_key: str) -> None:
    if not api_key or not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is required for Veo features")


def build_veo_media_obj(
    *,
    api_key: str,
    url: str | None,
    b64: str | None,
    file_uri: str | None,
    mime_type: str | None,
    expected_prefix: str,
    display_name: str,
    prefer_file_api: bool,
    inline_max_bytes: int = 15 * 1024 * 1024,
) -> dict[str, Any]:
    """
    Build a Veo media object using either:
    - inlineData: {mimeType, data}
    - fileData: {mimeType, fileUri}
    """
    if sum(bool(x) for x in (url, b64, file_uri)) != 1:
        raise RuntimeError("Provide exactly one of url, b64, or file_uri")

    if file_uri:
        mt = (mime_type or f"{expected_prefix}mp4").strip() or f"{expected_prefix}mp4"
        if not mt.startswith(expected_prefix):
            mt = f"{expected_prefix}mp4"
        return {"fileData": {"mimeType": mt, "fileUri": file_uri}}

    raw: bytes
    mt: str
    if url:
        raw, mt = download_http_bytes(
            url,
            max_bytes=200 * 1024 * 1024,
            expected_mime_prefix=expected_prefix,
            timeout_s=120,
        )
        mt = (mime_type or mt or guess_mime_type_from_url(url, default=f"{expected_prefix}mp4")).strip() or f"{expected_prefix}mp4"
    else:
        assert b64 is not None
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception:
            raise RuntimeError("b64 must be valid base64 (no data: prefix)")
        mt = (mime_type or f"{expected_prefix}mp4").strip() or f"{expected_prefix}mp4"

    if (not prefer_file_api) and len(raw) <= inline_max_bytes:
        return {"inlineData": {"mimeType": mt, "data": to_base64(raw)}}

    _ensure_api_key(api_key)
    ref = upload_bytes_resumable(api_key=api_key, data=raw, mime_type=mt, display_name=display_name, timeout_s=240)
    return {"fileData": {"mimeType": ref.mime_type, "fileUri": ref.uri}}


def _extract_operation_name(data: dict[str, Any]) -> str:
    name = str(data.get("name") or "").strip()
    if not name:
        raise RuntimeError(f"Missing operation name: {data}")
    return name


def extract_video_uris_from_operation(op: dict[str, Any]) -> list[str]:
    uris: list[str] = []

    # Variant A: response.generateVideoResponse.generatedSamples[...].video.uri
    resp = op.get("response") or {}
    gvr = resp.get("generateVideoResponse") or {}
    for sample in (gvr.get("generatedSamples") or []):
        v = (sample or {}).get("video") or {}
        uri = str(v.get("uri") or "").strip()
        if uri:
            uris.append(uri)

    # Variant B (SDK-shaped): response.generatedVideos[...].video.uri
    for gv in (resp.get("generatedVideos") or []):
        v = (gv or {}).get("video") or {}
        uri = str(v.get("uri") or "").strip()
        if uri:
            uris.append(uri)

    # Dedupe preserving order
    out: list[str] = []
    seen: set[str] = set()
    for u in uris:
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


class VeoClient:
    def __init__(self, cfg: VeoConfig) -> None:
        self._cfg = cfg

    def start_generation(
        self,
        *,
        prompt: str,
        aspect_ratio: str | None = None,
        resolution: str | None = None,
        duration_seconds: int | None = None,
        seed: int | None = None,
        person_generation: str | None = None,
        # Image-to-video / interpolation
        image_url: str | None = None,
        image_b64: str | None = None,
        image_file_uri: str | None = None,
        image_mime_type: str | None = None,
        last_frame_url: str | None = None,
        last_frame_b64: str | None = None,
        last_frame_file_uri: str | None = None,
        last_frame_mime_type: str | None = None,
        # Reference images (Veo 3.1 only)
        reference_images: list[dict[str, Any]] | None = None,
        # Video extension (Veo 3.1 only)
        video_url: str | None = None,
        video_b64: str | None = None,
        video_file_uri: str | None = None,
        video_mime_type: str | None = None,
        prefer_file_api: bool = False,
        timeout_s: int = 60,
    ) -> dict[str, Any]:
        _ensure_api_key(self._cfg.api_key)
        if not prompt or not prompt.strip():
            raise RuntimeError("prompt is required")

        instances: dict[str, Any] = {"prompt": prompt}

        if any([image_url, image_b64, image_file_uri]):
            instances["image"] = build_veo_media_obj(
                api_key=self._cfg.api_key,
                url=image_url,
                b64=image_b64,
                file_uri=image_file_uri,
                mime_type=image_mime_type,
                expected_prefix="image/",
                display_name="veo_image",
                prefer_file_api=prefer_file_api,
            )

        if any([last_frame_url, last_frame_b64, last_frame_file_uri]):
            instances["lastFrame"] = build_veo_media_obj(
                api_key=self._cfg.api_key,
                url=last_frame_url,
                b64=last_frame_b64,
                file_uri=last_frame_file_uri,
                mime_type=last_frame_mime_type,
                expected_prefix="image/",
                display_name="veo_last_frame",
                prefer_file_api=prefer_file_api,
            )

        if reference_images:
            instances["referenceImages"] = reference_images

        if any([video_url, video_b64, video_file_uri]):
            instances["video"] = build_veo_media_obj(
                api_key=self._cfg.api_key,
                url=video_url,
                b64=video_b64,
                file_uri=video_file_uri,
                mime_type=video_mime_type,
                expected_prefix="video/",
                display_name="veo_video",
                prefer_file_api=prefer_file_api,
            )

        parameters: dict[str, Any] = {}
        if aspect_ratio:
            parameters["aspectRatio"] = aspect_ratio
        if resolution:
            parameters["resolution"] = resolution
        if duration_seconds is not None:
            parameters["durationSeconds"] = str(int(duration_seconds))
        if seed is not None:
            parameters["seed"] = int(seed)
        if person_generation:
            parameters["personGeneration"] = person_generation

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._cfg.model}:predictLongRunning"
        headers = {"x-goog-api-key": self._cfg.api_key, "content-type": "application/json"}
        payload: dict[str, Any] = {"instances": [instances]}
        if parameters:
            payload["parameters"] = parameters

        resp = requests.post(url, headers=headers, data=json.dumps(payload), timeout=timeout_s)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Veo start non-JSON response: {resp.status_code} {resp.text[:2000]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Veo start error: {resp.status_code} {data}")

        # Ensure name exists (callers rely on it).
        _ = _extract_operation_name(data)
        return data

    def get_operation(self, *, operation_name: str, timeout_s: int = 30) -> dict[str, Any]:
        _ensure_api_key(self._cfg.api_key)
        name = (operation_name or "").strip()
        if not name:
            raise RuntimeError("operation_name is required")
        if not re.fullmatch(r"(?:models/[A-Za-z0-9_.-]+/)?operations/[A-Za-z0-9_.-]+", name):
            raise RuntimeError("operation_name must be a relative Google operation identifier")
        op_url = f"https://generativelanguage.googleapis.com/v1beta/{name}"

        headers = {"x-goog-api-key": self._cfg.api_key}
        resp = safe_get(op_url, headers=headers, timeout=timeout_s,
                        allowed_hosts={"generativelanguage.googleapis.com"}, max_bytes=1024 * 1024)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Veo op non-JSON response: {resp.status_code} {resp.text[:2000]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Veo op error: {resp.status_code} {data}")
        return data

    def download_video(self, *, video_uri: str, timeout_s: int = 180) -> bytes:
        _ensure_api_key(self._cfg.api_key)
        u = (video_uri or "").strip()
        if not u:
            raise RuntimeError("video_uri is required")
        p = urlparse(u)
        if p.scheme not in {"http", "https"}:
            raise RuntimeError("video_uri must be http/https")

        headers = {"x-goog-api-key": self._cfg.api_key}
        resp = safe_get(u, headers=headers, timeout=timeout_s, max_bytes=self._cfg.fetch_max_bytes,
                        allowed_hosts={"generativelanguage.googleapis.com"})
        if resp.status_code >= 400:
            raise RuntimeError(f"Veo download failed: {resp.status_code}")

        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > self._cfg.fetch_max_bytes:
                raise RuntimeError("Downloaded video exceeds server-side limit")
            chunks.append(chunk)
        return b"".join(chunks)
