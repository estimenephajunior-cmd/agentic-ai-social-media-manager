from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
import time

import requests
from backend.security.http import safe_get


@dataclass(frozen=True)
class StabilityV2BetaConfig:
    api_key: str
    # Optional metadata to help Stability support/debugging
    client_id: str | None = None
    client_user_id: str | None = None
    client_version: str | None = None


def _download_image_bytes(url: str, *, max_bytes: int = 9 * 1024 * 1024) -> tuple[bytes, str]:
    p = urlparse(url)
    if p.scheme not in {"http", "https"}:
        raise RuntimeError("image_url must be http/https")

    resp = safe_get(url, max_bytes=max_bytes, timeout=60)
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed to fetch image: {resp.status_code}")

    mime = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if not mime.startswith("image/"):
        mime = "image/png"

    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise RuntimeError("Image too large (Stability max request size is 10MiB)")
        chunks.append(chunk)
    return b"".join(chunks), mime


def _decode_b64(s: str) -> bytes:
    if len(s) > 12 * 1024 * 1024:
        raise RuntimeError("Image exceeds the inline size limit")
    try:
        return base64.b64decode(s, validate=True)
    except Exception:
        raise RuntimeError("image_b64 must be valid base64 (no data: prefix)")


def resolve_optional_image(
    *,
    image_url: str | None,
    image_b64: str | None,
    mime_type: str | None,
) -> tuple[bytes, str] | None:
    if not image_url and not image_b64:
        return None
    if image_url and image_b64:
        raise RuntimeError("Provide at most one of stability_image_url or stability_image_b64")

    if image_url:
        b, mt = _download_image_bytes(image_url)
        return b, (mime_type or mt)

    assert image_b64 is not None
    b = _decode_b64(image_b64)
    mt = (mime_type or "image/png").strip() or "image/png"
    if not mt.startswith("image/"):
        mt = "image/png"
    return b, mt


def resolve_required_image(
    *,
    image_url: str | None,
    image_b64: str | None,
    mime_type: str | None,
    field_name: str,
) -> tuple[bytes, str]:
    x = resolve_optional_image(image_url=image_url, image_b64=image_b64, mime_type=mime_type)
    if not x:
        raise RuntimeError(f"{field_name} is required")
    return x


def _fmt_to_content_type(output_format: str | None) -> str:
    f = (output_format or "png").lower().strip()
    if f == "webp":
        return "image/webp"
    if f == "jpeg" or f == "jpg":
        return "image/jpeg"
    return "image/png"


class StabilityV2BetaProvider:
    """
    StabilityAI REST API v2beta image generation.

    Services:
    - ultra: /v2beta/stable-image/generate/ultra  (optional image-to-image with strength)
    - core:  /v2beta/stable-image/generate/core   (text-to-image)
    - sd3:   /v2beta/stable-image/generate/sd3    (text-to-image and image-to-image; model selection)
    """

    name = "stability"

    def __init__(self, cfg: StabilityV2BetaConfig) -> None:
        self._cfg = cfg

    def _headers(self, *, accept: str = "image/*") -> dict[str, str]:
        if not self._cfg.api_key or not self._cfg.api_key.strip():
            raise RuntimeError("Stability not configured (set STABILITY_API_KEY).")
        h: dict[str, str] = {
            "authorization": f"Bearer {self._cfg.api_key}",
            "accept": accept,
        }
        if self._cfg.client_id:
            h["stability-client-id"] = self._cfg.client_id
        if self._cfg.client_user_id:
            h["stability-client-user-id"] = self._cfg.client_user_id
        if self._cfg.client_version:
            h["stability-client-version"] = self._cfg.client_version
        return h

    def _post_with_retries(
        self,
        url: str,
        *,
        headers: dict[str, str],
        files: dict[str, Any],
        data: dict[str, Any],
        timeout_s: int,
        attempts: int = 3,
    ) -> requests.Response:
        last: Exception | None = None
        for i in range(max(1, attempts)):
            try:
                return requests.post(url, headers=headers, files=files, data=data, timeout=timeout_s)
            except Exception as e:
                last = e
                # Backoff: 1s, 2s, 4s...
                time.sleep(min(2**i, 6))
        assert last is not None
        raise RuntimeError(f"Stability request failed after retries: {last}")

    def generate(
        self,
        *,
        service: str,
        prompt: str,
        negative_prompt: str | None = None,
        aspect_ratio: str | None = None,
        seed: int | None = None,
        output_format: str | None = None,
        style_preset: str | None = None,
        # Ultra + SD3 image-to-image
        init_image: tuple[bytes, str] | None = None,
        strength: float | None = None,
        # SD3 specific
        mode: str | None = None,
        sd3_model: str | None = None,
        cfg_scale: float | None = None,
        timeout_s: int = 180,
    ) -> bytes:
        svc = (service or "").lower().strip()
        if svc not in {"ultra", "core", "sd3"}:
            raise RuntimeError("stability_service must be one of: ultra, core, sd3")

        url = f"https://api.stability.ai/v2beta/stable-image/generate/{svc}"
        headers = self._headers(accept="image/*")

        data: dict[str, Any] = {"prompt": prompt}
        if negative_prompt:
            data["negative_prompt"] = negative_prompt
        if aspect_ratio:
            data["aspect_ratio"] = aspect_ratio
        if output_format:
            data["output_format"] = output_format
        if style_preset and svc in {"ultra", "core", "sd3"}:
            data["style_preset"] = style_preset
        if seed is not None:
            data["seed"] = int(seed)

        files: dict[str, Any] = {"none": ""}  # forces multipart/form-data even without an image

        if init_image is not None:
            if strength is None:
                raise RuntimeError("stability_strength is required when providing an init image")
            if not (0.0 <= float(strength) <= 1.0):
                raise RuntimeError("stability_strength must be between 0 and 1")
            img_bytes, img_mime = init_image
            files["image"] = ("image", img_bytes, img_mime)
            data["strength"] = float(strength)

        if svc == "sd3":
            m = (mode or "text-to-image").strip()
            if m not in {"text-to-image", "image-to-image"}:
                raise RuntimeError("stability_mode must be text-to-image or image-to-image")
            data["mode"] = m
            if m == "image-to-image" and init_image is None:
                raise RuntimeError("sd3 image-to-image requires an init image")
            if sd3_model:
                data["model"] = sd3_model
            if cfg_scale is not None:
                data["cfg_scale"] = float(cfg_scale)

        # Core doesn't accept init_image.
        if svc == "core" and init_image is not None:
            raise RuntimeError("stability core does not support init image")

        resp = self._post_with_retries(url, headers=headers, files=files, data=data, timeout_s=timeout_s)
        if resp.status_code == 200:
            return resp.content

        # Errors are JSON per docs; handle non-JSON defensively.
        try:
            j = resp.json()
        except ValueError:
            raise RuntimeError(f"Stability error: {resp.status_code} {resp.text[:2000]}")
        raise RuntimeError(f"Stability error: {resp.status_code} {j}")

    def remove_background(
        self,
        *,
        image: tuple[bytes, str],
        output_format: str | None = None,
        timeout_s: int = 180,
    ) -> bytes:
        """
        Remove background: POST /v2beta/stable-image/edit/remove-background
        """
        url = "https://api.stability.ai/v2beta/stable-image/edit/remove-background"
        headers = self._headers(accept="image/*")
        data: dict[str, Any] = {}
        if output_format:
            data["output_format"] = (output_format or "").lower().strip()
        img_bytes, img_mime = image
        files: dict[str, Any] = {"image": ("image", img_bytes, img_mime)}

        resp = self._post_with_retries(url, headers=headers, files=files, data=data, timeout_s=timeout_s)
        if resp.status_code == 200:
            return resp.content
        try:
            j = resp.json()
        except ValueError:
            raise RuntimeError(f"Stability remove-background error: {resp.status_code} {resp.text[:2000]}")
        raise RuntimeError(f"Stability remove-background error: {resp.status_code} {j}")

    def replace_background_and_relight_start(
        self,
        *,
        subject_image: tuple[bytes, str],
        background_prompt: str | None = None,
        background_reference: tuple[bytes, str] | None = None,
        light_reference: tuple[bytes, str] | None = None,
        light_source_direction: str | None = None,
        light_source_strength: float | None = None,
        foreground_prompt: str | None = None,
        negative_prompt: str | None = None,
        preserve_original_subject: bool | None = None,
        original_background_depth: float | None = None,
        keep_original_background: bool | None = None,
        seed: int | None = None,
        output_format: str | None = None,
        timeout_s: int = 180,
    ) -> str:
        """
        Async Replace Background and Relight.

        Starts a job and returns an id. Poll using fetch_async_result(id).

        Endpoint (per Stability v2beta docs):
        POST /v2beta/stable-image/edit/replace-background-and-relight
        """
        url = "https://api.stability.ai/v2beta/stable-image/edit/replace-background-and-relight"
        headers = self._headers(accept="application/json")

        subj_bytes, subj_mime = subject_image
        files: dict[str, Any] = {"subject_image": ("subject_image", subj_bytes, subj_mime)}

        if background_reference is not None:
            bg_bytes, bg_mime = background_reference
            files["background_reference"] = ("background_reference", bg_bytes, bg_mime)
        if light_reference is not None:
            lr_bytes, lr_mime = light_reference
            files["light_reference"] = ("light_reference", lr_bytes, lr_mime)

        data: dict[str, Any] = {}
        if background_prompt:
            data["background_prompt"] = background_prompt
        if light_source_direction:
            data["light_source_direction"] = light_source_direction
        if light_source_strength is not None:
            data["light_source_strength"] = float(light_source_strength)
        if foreground_prompt:
            data["foreground_prompt"] = foreground_prompt
        if negative_prompt:
            data["negative_prompt"] = negative_prompt
        if preserve_original_subject is not None:
            data["preserve_original_subject"] = bool(preserve_original_subject)
        if original_background_depth is not None:
            data["original_background_depth"] = float(original_background_depth)
        if keep_original_background is not None:
            data["keep_original_background"] = bool(keep_original_background)
        if seed is not None:
            data["seed"] = int(seed)
        if output_format:
            data["output_format"] = (output_format or "").lower().strip()

        resp = self._post_with_retries(url, headers=headers, files=files, data=data, timeout_s=timeout_s)
        try:
            j = resp.json()
        except ValueError:
            raise RuntimeError(f"Stability replace-background-and-relight non-JSON response: {resp.status_code} {resp.text[:2000]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Stability replace-background-and-relight start error: {resp.status_code} {j}")

        # Common shape: { id: "..." }
        job_id = str(j.get("id") or j.get("result_id") or j.get("request_id") or "").strip()
        if not job_id:
            raise RuntimeError(f"Stability replace-background-and-relight missing id: {j}")
        return job_id

    def fetch_async_result(
        self,
        *,
        job_id: str,
        output_format: str | None = None,
        timeout_s: int = 120,
    ) -> dict[str, Any]:
        """
        Poll for an async result id.

        We try a small set of likely Stability v2beta result endpoints because the exact path varies
        across services (some use /result/{id}, others use /results/{id}).
        """
        jid = (job_id or "").strip()
        if not jid:
            raise RuntimeError("job_id is required")

        # Known working endpoint for async edits (returns JSON with base64 `result`).
        # Docs: "poll at results/{id}".
        candidates = [
            f"https://api.stability.ai/v2beta/results/{jid}",
            # Keep a few legacy guesses for robustness.
            f"https://api.stability.ai/v2beta/stable-image/results/{jid}",
            f"https://api.stability.ai/v2beta/stable-image/edit/replace-background-and-relight/results/{jid}",
        ]

        headers_json = self._headers(accept="application/json")
        params: dict[str, Any] = {}
        if output_format:
            params["output_format"] = (output_format or "").lower().strip()

        last_err: RuntimeError | None = None
        for u in candidates:
            try:
                resp = requests.get(u, headers=headers_json, params=params or None, timeout=timeout_s)
            except Exception as e:
                last_err = RuntimeError(f"Async result request failed: {e}")
                time.sleep(1)
                continue
            if resp.status_code in (202, 204):
                return {"status": "running", "endpoint_used": u}
            if resp.status_code == 200:
                # Most commonly: {"result": "<base64>"}
                try:
                    j = resp.json()
                except ValueError:
                    # Some endpoints may return raw bytes even with accept json; treat as succeeded.
                    return {
                        "status": "succeeded",
                        "content_type": (resp.headers.get("content-type") or _fmt_to_content_type(output_format)).split(";", 1)[0],
                        "bytes": resp.content,
                        "endpoint_used": u,
                    }

                if isinstance(j, dict) and isinstance(j.get("result"), str) and j["result"].strip():
                    try:
                        b = base64.b64decode(j["result"])
                    except Exception:
                        raise RuntimeError("Async result contained invalid base64 image data")
                    return {
                        "status": "succeeded",
                        "content_type": _fmt_to_content_type(output_format),
                        "bytes": b,
                        "endpoint_used": u,
                        "raw_json": j,
                    }

                # Some APIs may return status in JSON.
                status = str((j or {}).get("status") or (j or {}).get("state") or "").lower()
                if status in {"running", "pending", "processing"}:
                    return {"status": "running", "endpoint_used": u, "raw_json": j}
                last_err = RuntimeError(f"Async result unexpected JSON: {j}")
                continue
            if resp.status_code == 404:
                last_err = RuntimeError(f"Not found at {u}")
                continue

            # Some endpoints might return JSON errors even when accept=image/*
            try:
                j = resp.json()
            except ValueError:
                last_err = RuntimeError(f"Async result error: {resp.status_code} {resp.text[:2000]}")
                continue
            last_err = RuntimeError(f"Async result error: {resp.status_code} {j}")

        if last_err:
            raise last_err
        raise RuntimeError("Async result: no endpoints to try")
