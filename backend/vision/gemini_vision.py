from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests
from backend.security.http import safe_get


@dataclass(frozen=True)
class GeminiVisionConfig:
    api_key: str
    model: str


def _guess_mime_type(url: str) -> str:
    u = url.lower()
    if u.endswith(".png"):
        return "image/png"
    if u.endswith(".webp"):
        return "image/webp"
    if u.endswith(".gif"):
        return "image/gif"
    if u.endswith(".heic"):
        return "image/heic"
    if u.endswith(".heif"):
        return "image/heif"
    return "image/jpeg"


def _download_image_bytes(url: str, *, max_bytes: int = 15 * 1024 * 1024) -> tuple[bytes, str]:
    p = urlparse(url)
    if p.scheme not in {"http", "https"}:
        raise RuntimeError("image_url must be http/https")

    resp = safe_get(url, max_bytes=max_bytes, timeout=30)
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed to fetch image: {resp.status_code}")

    mime = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
    if not mime.startswith("image/"):
        mime = _guess_mime_type(url)

    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise RuntimeError("Image too large (inline limit). Use a smaller image.")
        chunks.append(chunk)
    return b"".join(chunks), mime


def _parse_json_text(text: str) -> Any:
    s = (text or "").strip()
    if not s:
        raise RuntimeError("Gemini returned empty text")

    # Strip markdown fences if the model returns them despite instructions.
    if s.startswith("```"):
        lines = s.splitlines()
        # Drop first fence line and last fence line if present.
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()

    return json.loads(s)


class GeminiVisionClient:
    def __init__(self, cfg: GeminiVisionConfig) -> None:
        self._cfg = cfg

    def generate_text_from_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        prompt: str,
        system_instruction: str | None = None,
        response_mime_type: str = "text/plain",
        timeout_s: int = 90,
    ) -> str:
        if not self._cfg.api_key or not self._cfg.api_key.strip():
            raise RuntimeError("GEMINI_API_KEY is required for vision features")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._cfg.model}:generateContent"
        headers = {"x-goog-api-key": self._cfg.api_key, "content-type": "application/json"}

        parts: list[dict[str, Any]] = [
            {
                "inline_data": {
                    "mime_type": mime_type,
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }
            },
            {"text": prompt},
        ]

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseMimeType": response_mime_type, "temperature": 1.0},
        }
        if system_instruction:
            payload["system_instruction"] = {"parts": [{"text": system_instruction}]}

        resp = requests.post(url, headers=headers, json=payload, timeout=timeout_s)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Gemini non-JSON response: {resp.status_code} {resp.text[:2000]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini error: {resp.status_code} {data}")

        for cand in (data.get("candidates") or []):
            content = cand.get("content") or {}
            for part in (content.get("parts") or []):
                if isinstance(part, dict) and part.get("text"):
                    return str(part["text"])

        raise RuntimeError("Gemini response missing text")

    def generate_json_from_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        prompt: str,
        system_instruction: str | None = None,
        timeout_s: int = 90,
    ) -> Any:
        txt = self.generate_text_from_image(
            image_bytes=image_bytes,
            mime_type=mime_type,
            prompt=prompt,
            system_instruction=system_instruction,
            response_mime_type="application/json",
            timeout_s=timeout_s,
        )
        return _parse_json_text(txt)


def resolve_image_input(
    *,
    image_url: str | None,
    image_b64: str | None,
    mime_type: str | None,
) -> tuple[bytes, str]:
    if bool(image_url) == bool(image_b64):
        raise RuntimeError("Provide exactly one of image_url or image_b64")

    if image_url:
        b, m = _download_image_bytes(image_url)
        return b, (mime_type or m)

    assert image_b64 is not None
    if len(image_b64) > 20 * 1024 * 1024:
        raise RuntimeError("Image exceeds the inline size limit")
    try:
        b = base64.b64decode(image_b64, validate=True)
    except Exception:
        raise RuntimeError("image_b64 must be valid base64 (no data: prefix)")

    m = (mime_type or "image/jpeg").strip() or "image/jpeg"
    if not m.startswith("image/"):
        m = "image/jpeg"
    return b, m

