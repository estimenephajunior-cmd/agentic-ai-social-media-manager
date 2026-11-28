from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import requests

from backend.video_engine.gemini_files import (
    GeminiFileRef,
    download_http_bytes,
    guess_mime_type_from_url,
    to_base64,
    upload_bytes_resumable,
)


@dataclass(frozen=True)
class GeminiVideoConfig:
    api_key: str
    model: str
    # Inline bytes (prompt + system + bytes) are capped by Gemini at ~20MB.
    # Keep a lower default to leave room for prompt/system overhead.
    inline_max_bytes: int = 15 * 1024 * 1024
    fetch_max_bytes: int = 200 * 1024 * 1024


def _parse_gemini_text_response(data: dict[str, Any]) -> str:
    for cand in (data.get("candidates") or []):
        content = cand.get("content") or {}
        for part in (content.get("parts") or []):
            if isinstance(part, dict) and part.get("text"):
                return str(part["text"])
    raise RuntimeError(f"Gemini response missing text: {data}")


class GeminiVideoClient:
    def __init__(self, cfg: GeminiVideoConfig) -> None:
        self._cfg = cfg

    def _ensure_key(self) -> None:
        if not self._cfg.api_key or not self._cfg.api_key.strip():
            raise RuntimeError("GEMINI_API_KEY is required for video features")

    def _generate_content(
        self,
        *,
        parts: list[dict[str, Any]],
        system_instruction: str | None,
        response_mime_type: str,
        timeout_s: int,
    ) -> dict[str, Any]:
        self._ensure_key()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._cfg.model}:generateContent"
        headers = {"x-goog-api-key": self._cfg.api_key, "content-type": "application/json"}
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
        return data

    def _resolve_video_part(
        self,
        *,
        video_url: str | None,
        video_b64: str | None,
        video_file_uri: str | None,
        mime_type: str | None,
        prefer_file_api: bool,
        display_name: str,
    ) -> dict[str, Any]:
        if sum(bool(x) for x in (video_url, video_b64, video_file_uri)) != 1:
            raise RuntimeError("Provide exactly one of video_url, video_b64, or video_file_uri")

        if video_file_uri:
            mt = (mime_type or "video/mp4").strip() or "video/mp4"
            if not mt.startswith("video/"):
                mt = "video/mp4"
            return {"file_data": {"mime_type": mt, "file_uri": video_file_uri}}

        if video_url:
            raw, mt = download_http_bytes(
                video_url,
                max_bytes=self._cfg.fetch_max_bytes,
                expected_mime_prefix="video/",
                timeout_s=90,
            )
            mt = (mime_type or mt or guess_mime_type_from_url(video_url, default="video/mp4")).strip() or "video/mp4"
        else:
            assert video_b64 is not None
            try:
                import base64

                raw = base64.b64decode(video_b64, validate=True)
            except Exception:
                raise RuntimeError("video_b64 must be valid base64 (no data: prefix)")
            mt = (mime_type or "video/mp4").strip() or "video/mp4"

        if (not prefer_file_api) and len(raw) <= self._cfg.inline_max_bytes:
            return {"inline_data": {"mime_type": mt, "data": to_base64(raw)}}

        # Upload via Files API and reference it.
        ref: GeminiFileRef = upload_bytes_resumable(
            api_key=self._cfg.api_key,
            data=raw,
            mime_type=mt,
            display_name=display_name,
            timeout_s=180,
        )
        return {"file_data": {"mime_type": ref.mime_type, "file_uri": ref.uri}}

    def understand_video(
        self,
        *,
        prompt: str,
        video_url: str | None = None,
        video_b64: str | None = None,
        video_file_uri: str | None = None,
        mime_type: str | None = None,
        system_instruction: str | None = None,
        response_mime_type: str = "text/plain",
        prefer_file_api: bool = False,
        timeout_s: int = 180,
    ) -> str:
        """
        Video understanding via Gemini generateContent.

        - For smaller videos: inline_data (base64)
        - For larger videos: Files API upload + file_data reference
        """
        video_part = self._resolve_video_part(
            video_url=video_url,
            video_b64=video_b64,
            video_file_uri=video_file_uri,
            mime_type=mime_type,
            prefer_file_api=prefer_file_api,
            display_name="video",
        )
        parts = [video_part, {"text": prompt}]
        data = self._generate_content(
            parts=parts,
            system_instruction=system_instruction,
            response_mime_type=response_mime_type,
            timeout_s=timeout_s,
        )
        return _parse_gemini_text_response(data)

    def understand_video_json(
        self,
        *,
        prompt: str,
        video_url: str | None = None,
        video_b64: str | None = None,
        video_file_uri: str | None = None,
        mime_type: str | None = None,
        system_instruction: str | None = None,
        prefer_file_api: bool = False,
        timeout_s: int = 180,
    ) -> Any:
        txt = self.understand_video(
            prompt=prompt,
            video_url=video_url,
            video_b64=video_b64,
            video_file_uri=video_file_uri,
            mime_type=mime_type,
            system_instruction=system_instruction,
            response_mime_type="application/json",
            prefer_file_api=prefer_file_api,
            timeout_s=timeout_s,
        )
        s = (txt or "").strip()
        if not s:
            raise RuntimeError("Gemini returned empty JSON text")
        if s.startswith("```"):
            lines = s.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            s = "\n".join(lines).strip()
        return json.loads(s)

