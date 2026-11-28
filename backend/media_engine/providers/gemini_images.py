from __future__ import annotations

import base64
from typing import Any

import requests


def _aspect_ratio(w: int, h: int) -> str:
    # Map to a supported ratio string, picking the closest common one.
    if w <= 0 or h <= 0:
        return "1:1"
    r = w / h
    candidates = {
        "1:1": 1.0,
        "16:9": 16 / 9,
        "9:16": 9 / 16,
        "4:5": 4 / 5,
        "5:4": 5 / 4,
        "4:3": 4 / 3,
        "3:4": 3 / 4,
        "3:2": 3 / 2,
        "2:3": 2 / 3,
        "21:9": 21 / 9,
    }
    best = min(candidates.items(), key=lambda kv: abs(kv[1] - r))[0]
    return best


def _image_size(w: int, h: int) -> str:
    mx = max(w, h)
    if mx <= 512:
        return "512"
    if mx <= 1024:
        return "1K"
    if mx <= 2048:
        return "2K"
    return "4K"


class GeminiNativeImageProvider:
    """
    Gemini native image generation ("Nano Banana") using REST generateContent.
    """

    name = "gemini"

    def __init__(self, *, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    def generate(self, *, prompt: str, size: tuple[int, int]) -> bytes:
        if not self._api_key or not self._api_key.strip():
            raise RuntimeError("Gemini image generation not configured (set GEMINI_API_KEY).")

        w, h = size
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"
        headers = {"x-goog-api-key": self._api_key, "content-type": "application/json"}
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": _aspect_ratio(w, h), "imageSize": _image_size(w, h)},
            },
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=180)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Gemini image non-JSON response: {resp.status_code} {resp.text[:2000]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini image error: {resp.status_code} {data}")

        for cand in (data.get("candidates") or []):
            content = cand.get("content") or {}
            for part in (content.get("parts") or []):
                if not isinstance(part, dict):
                    continue
                inline = part.get("inline_data") or part.get("inlineData")
                if not inline:
                    continue
                b64_data = inline.get("data")
                if isinstance(b64_data, str) and b64_data.strip():
                    return base64.b64decode(b64_data)

        raise RuntimeError("Gemini image response missing inline_data")

