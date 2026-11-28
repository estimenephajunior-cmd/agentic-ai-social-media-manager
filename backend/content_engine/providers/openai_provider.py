from __future__ import annotations

import json
from typing import Any

import requests

from config.settings import settings
from backend.content_engine.providers.base import LLMProvider


class OpenAIProvider(LLMProvider):
    """
    Minimal OpenAI text provider using the Responses API over HTTPS.

    We keep this dependency-free (requests only) so the platform can run in Docker easily.
    """

    name = "openai"

    def __init__(self, *, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    def _candidate_models(self) -> list[str]:
        # Ensure the explicitly configured model is always tried first.
        seen: set[str] = set()
        out: list[str] = []
        for m in [self._model] + [
            x.strip() for x in (settings.openai_text_model_fallbacks or "").split(",") if x.strip()
        ]:
            if m and m not in seen:
                seen.add(m)
                out.append(m)
        return out or [self._model]

    @staticmethod
    def _looks_like_model_issue(status_code: int, data: dict[str, Any]) -> bool:
        if status_code in (404, 403):
            return True
        if status_code != 400:
            return False
        err = (data or {}).get("error") or {}
        msg = str(err.get("message") or "").lower()
        code = str(err.get("code") or "").lower()
        # Model unavailability shows up in a few different shapes.
        return (
            "model" in msg
            and ("not found" in msg or "does not exist" in msg or "no such model" in msg or "access" in msg)
        ) or code in {"model_not_found", "invalid_model"}

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = "https://api.openai.com/v1/responses"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        last_err: RuntimeError | None = None
        for model in self._candidate_models():
            payload = {
                "model": model,
                "input": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "text": {"format": {"type": "json_object"}},
            }

            resp = requests.post(url, headers=headers, json=payload, timeout=60)
            try:
                data = resp.json()
            except ValueError:
                raise RuntimeError(f"OpenAI non-JSON response: {resp.status_code} {resp.text[:2000]}")

            if resp.status_code >= 400:
                # Don't retry a bad API key.
                if resp.status_code == 401:
                    raise RuntimeError(f"OpenAI auth error: {resp.status_code} {data}")
                if self._looks_like_model_issue(resp.status_code, data):
                    last_err = RuntimeError(f"OpenAI model error with {model}: {resp.status_code} {data}")
                    continue
                raise RuntimeError(f"OpenAI error: {resp.status_code} {data}")

            # Responses API returns output items; find the first text chunk.
            out_text = None
            for item in data.get("output", []):
                for c in item.get("content", []):
                    if c.get("type") == "output_text" and c.get("text"):
                        out_text = c["text"]
                        break
                if out_text:
                    break

            if not out_text:
                # Some responses may include a top-level output_text (older shapes).
                out_text = data.get("output_text")

            if not out_text:
                raise RuntimeError(f"OpenAI: no output_text found in response: {data}")

            try:
                return json.loads(out_text)
            except json.JSONDecodeError as e:
                raise RuntimeError(f"OpenAI returned invalid JSON: {e}: {out_text[:2000]}")

        if last_err:
            raise last_err
        raise RuntimeError("OpenAI: no candidate models to try")
