from __future__ import annotations

import base64
import requests
from config.settings import settings
from backend.security.http import safe_get


class OpenAIImagesProvider:
    name = "openai"

    def __init__(self, *, api_key: str, model: str) -> None:
        self._api_key, self._model = api_key, model
        self.model_used = model

    def generate_result(self, *, prompt: str, size: str = "1024x1024") -> dict:
        candidates = list(dict.fromkeys([self._model] + [
            m.strip() for m in settings.openai_image_model_fallbacks.split(",") if m.strip()
        ]))
        for index, model in enumerate(candidates):
            payload = {"model": model, "prompt": prompt, "size": size}
            if model.startswith("dall-e-"):
                payload["response_format"] = "b64_json"
            resp = requests.post("https://api.openai.com/v1/images/generations",
                                 headers={"Authorization": f"Bearer {self._api_key}"},
                                 json=payload, timeout=180, allow_redirects=False)
            try:
                data = resp.json()
            except ValueError:
                raise RuntimeError(f"OpenAI images returned non-JSON HTTP {resp.status_code}")
            if resp.status_code >= 400:
                error = data.get("error") or {}
                code = str(error.get("code") or "").lower()
                if index + 1 < len(candidates) and (resp.status_code == 404 or code in {"model_not_found", "invalid_model"}):
                    continue
                raise RuntimeError(f"OpenAI images error: HTTP {resp.status_code} ({code or 'request_failed'})")
            if resp.status_code >= 300:
                raise RuntimeError("Unexpected image API redirect")
            item = (data.get("data") or [{}])[0]
            if not item.get("b64_json") and not item.get("url"):
                raise RuntimeError("OpenAI images response missing image data")
            self.model_used = model
            return item
        raise RuntimeError("No image generation models available")

    def generate(self, *, prompt: str, size: str = "1024x1024") -> bytes:
        item = self.generate_result(prompt=prompt, size=size)
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"], validate=True)
        response = safe_get(item["url"], max_bytes=20 * 1024 * 1024, timeout=60)
        response.raise_for_status()
        return response.content
