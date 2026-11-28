from __future__ import annotations

from typing import Any


QUOTE_TEMPLATES: list[str] = [
    "quote_1_black_serif_big",
    "quote_2_white_minimal_left",
    "quote_3_photo_bold_center",
    "quote_4_photo_bottom_center",
    "quote_5_paper_angle",
    "quote_6_sunset_serif",
    "quote_7_handdrawn",
    "quote_8_black_center",
    "quote_9_white_center",
    # Twitter-style quote cards (rendered via twitter_style renderer when selected).
    "twitter_light",
    "twitter_dark",
]


PHOTO_TEMPLATES: set[str] = {
    "quote_3_photo_bold_center",
    "quote_4_photo_bottom_center",
    "quote_6_sunset_serif",
}


def pick_quote_template(template_mix: dict[str, Any] | None) -> str:
    """
    Weighted pick for *quote_image rendering*.

    Any unknown keys are ignored. If weights are missing/invalid/zero, defaults to quote_8_black_center.
    """
    import random

    mix = template_mix or {}
    if not isinstance(mix, dict):
        return "quote_8_black_center"

    candidates: list[tuple[str, float]] = []
    for key in QUOTE_TEMPLATES:
        try:
            w = float(mix.get(key, 0.0))
        except Exception:
            w = 0.0
        if w > 0:
            candidates.append((key, w))

    if not candidates:
        # Default behavior: allow all templates equally (good UX for existing agents).
        candidates = [(k, 1.0) for k in QUOTE_TEMPLATES]

    total = sum(w for _, w in candidates)
    if total <= 0:
        return "quote_8_black_center"

    r = random.random() * total
    acc = 0.0
    for key, w in candidates:
        acc += w
        if r <= acc:
            return key
    return candidates[-1][0]
