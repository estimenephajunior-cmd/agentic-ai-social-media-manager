from __future__ import annotations

import json
from typing import Any

import requests

from backend.content_engine.providers.base import LLMProvider


class AnthropicProvider(LLMProvider):
    """
    Minimal Anthropic (Claude) provider using the Messages API over HTTPS.

    We request JSON-only output and then parse the resulting text into a dict.
    """

    name = "anthropic"

    def __init__(self, *, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self._model,
            "max_tokens": 900,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
            # Best-effort JSON steering; Claude can still sometimes wrap with text.
            "temperature": 0.6,
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Anthropic non-JSON response: {resp.status_code} {resp.text[:2000]}")

        if resp.status_code >= 400:
            raise RuntimeError(f"Anthropic error: {resp.status_code} {data}")

        out_text = None
        for item in data.get("content", []) or []:
            if item.get("type") == "text" and item.get("text"):
                out_text = item["text"]
                break

        if not out_text:
            raise RuntimeError(f"Anthropic: no text content found in response: {data}")

        # Try strict parse, then best-effort extract first JSON object.
        try:
            return json.loads(out_text)
        except json.JSONDecodeError:
            start = out_text.find("{")
            end = out_text.rfind("}")
            if start >= 0 and end > start:
                chunk = out_text[start : end + 1]
                try:
                    return json.loads(chunk)
                except json.JSONDecodeError as e:
                    raise RuntimeError(f"Anthropic returned invalid JSON: {e}: {chunk[:2000]}")
            raise RuntimeError(f"Anthropic returned invalid JSON: {out_text[:2000]}")

