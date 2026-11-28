from __future__ import annotations

import random
from typing import Any

from backend.agents.types import ContentType


def _pick_weighted(weights: dict[str, Any]) -> ContentType:
    """
    Pick a legacy content category from an agent's content_mix mapping.

    Allowed keys: meme, educational, news, community, text, story
    """
    allowed: list[ContentType] = ["meme", "educational", "news", "community", "text", "story"]
    items: list[tuple[ContentType, float]] = []
    for k, v in (weights or {}).items():
        if k not in allowed:
            continue
        try:
            w = float(v)
        except Exception:
            continue
        if w > 0:
            items.append((k, w))

    if not items:
        return "text"

    total = sum(w for _, w in items)
    r = random.random() * total
    upto = 0.0
    for k, w in items:
        upto += w
        if upto >= r:
            return k
    return items[-1][0]


def pick_content_category(content_mix: dict[str, Any]) -> ContentType:
    return _pick_weighted(content_mix or {})
