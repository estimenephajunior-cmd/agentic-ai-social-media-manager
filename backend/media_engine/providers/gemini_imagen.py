from __future__ import annotations

import base64
from typing import Any

import requests


class ImagenProvider:
    """
    Imagen image generation via Gemini API REST predict endpoint.

    Model examples:
    - imagen-4.0-generate-001
    - imagen-4.0-ultra-generate-001
    - imagen-4.0-fast-generate-001
    """

    name = "imagen"

    def __init__(self, *, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    @staticmethod
    def _extract_images(data: dict[str, Any]) -> list[bytes]:
        out: list[bytes] = []

        # Common REST shape: predictions -> [{...}]
        preds = data.get("predictions")
        if isinstance(preds, list):
            for p in preds:
                if not isinstance(p, dict):
                    continue
                # A few observed/SDK-ish variants.
                for key_path in (
                    ("bytesBase64Encoded",),
                    ("imageBytes",),
                    ("image", "bytesBase64Encoded"),
                    ("image", "imageBytes"),
                    ("image", "image", "imageBytes"),
                ):
                    cur: Any = p
                    ok = True
                    for k in key_path:
                        if not isinstance(cur, dict) or k not in cur:
                            ok = False
                            break
                        cur = cur[k]
                    if ok and isinstance(cur, str) and cur.strip():
                        out.append(base64.b64decode(cur))
                        break

        # JS SDK shape: generatedImages -> [{image:{imageBytes}}]
        gi = data.get("generatedImages") or data.get("generated_images")
        if isinstance(gi, list):
            for item in gi:
                if not isinstance(item, dict):
                    continue
                img = item.get("image") or {}
                if isinstance(img, dict):
                    b64s = img.get("imageBytes") or img.get("bytesBase64Encoded")
                    if isinstance(b64s, str) and b64s.strip():
                        out.append(base64.b64decode(b64s))

        # Dedupe: sometimes both branches hit.
        deduped: list[bytes] = []
        seen: set[int] = set()
        for b in out:
            h = hash(b)
            if h in seen:
                continue
            seen.add(h)
            deduped.append(b)
        return deduped

    def generate(
        self,
        *,
        prompt: str,
        sample_count: int = 1,
        aspect_ratio: str | None = None,
        image_size: str | None = None,
        person_generation: str | None = None,
        timeout_s: int = 180,
    ) -> list[bytes]:
        if not self._api_key or not self._api_key.strip():
            raise RuntimeError("Imagen not configured (set GEMINI_API_KEY).")

        n = int(sample_count)
        if n < 1 or n > 4:
            raise RuntimeError("Imagen sample_count must be between 1 and 4")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:predict"
        headers = {"x-goog-api-key": self._api_key, "content-type": "application/json"}

        params: dict[str, Any] = {"sampleCount": n}
        if aspect_ratio:
            params["aspectRatio"] = aspect_ratio
        if image_size:
            params["imageSize"] = image_size
        if person_generation:
            params["personGeneration"] = person_generation

        payload: dict[str, Any] = {"instances": [{"prompt": prompt}], "parameters": params}

        resp = requests.post(url, headers=headers, json=payload, timeout=timeout_s)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Imagen non-JSON response: {resp.status_code} {resp.text[:2000]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Imagen error: {resp.status_code} {data}")

        images = self._extract_images(data)
        if not images:
            raise RuntimeError(f"Imagen response missing images: {data}")
        return images

