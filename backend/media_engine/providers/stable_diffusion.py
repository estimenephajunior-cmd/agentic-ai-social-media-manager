from __future__ import annotations

import base64
from typing import Any

import requests


class StableDiffusionA1111Provider:
    name = "stable_diffusion"

    def __init__(self, *, api_url: str) -> None:
        self._api_url = api_url.rstrip("/")

    def txt2img(self, *, prompt: str, size: str = "1024x1024") -> bytes:
        w, h = 1024, 1024
        try:
            w, h = [int(x) for x in size.lower().split("x", 1)]
        except Exception:
            pass

        payload: dict[str, Any] = {
            "prompt": prompt,
            "width": w,
            "height": h,
            "steps": 25,
            "cfg_scale": 7,
            "sampler_index": "DPM++ 2M",
        }
        resp = requests.post(f"{self._api_url}/sdapi/v1/txt2img", json=payload, timeout=180)
        resp.raise_for_status()
        data = resp.json()
        imgs = data.get("images") or []
        if not imgs:
            raise RuntimeError("Stable Diffusion returned no images")
        b64 = imgs[0]
        return base64.b64decode(b64)

