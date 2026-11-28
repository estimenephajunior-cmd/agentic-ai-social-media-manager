from __future__ import annotations

import json
from typing import Any

import requests


class GeminiProvider:
    """
    Gemini text provider using the REST API (generateContent).

    We use `responseMimeType=application/json` so the model returns JSON text
    compatible with the platform's JSON-only LLM contract.
    """

    name = "gemini"

    def __init__(self, *, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        if not self._api_key or not self._api_key.strip():
            raise RuntimeError("GEMINI_API_KEY is required when using Gemini")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"
        headers = {"x-goog-api-key": self._api_key, "content-type": "application/json"}
        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                # Gemini docs recommend default temperature=1.0; keep it explicit.
                "temperature": 1.0,
            },
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=90)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Gemini non-JSON response: {resp.status_code} {resp.text[:2000]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini error: {resp.status_code} {data}")

        text = None
        for cand in (data.get("candidates") or []):
            content = cand.get("content") or {}
            for part in (content.get("parts") or []):
                if isinstance(part, dict) and part.get("text"):
                    text = str(part["text"])
                    break
            if text:
                break

        if not text:
            raise RuntimeError(f"Gemini: missing text in response: {data}")

        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Gemini returned invalid JSON: {e}: {text[:2000]}")

