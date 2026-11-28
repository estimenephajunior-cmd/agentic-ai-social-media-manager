from __future__ import annotations

from backend.media_engine.models import MediaKind


def build_image_prompt(*, kind: MediaKind, title: str | None, text: str | None, top_text: str | None, bottom_text: str | None) -> str:
    """
    Generate a visual prompt for generative image models (Stable Diffusion / DALL·E).

    This prompt is intentionally conservative and brand-agnostic for now.
    """
    if kind == "meme":
        caption = "high quality meme template style, clean composition"
        t = (text or "").strip()
        return f"{caption}. Scene inspired by: {t}" if t else caption

    if kind == "quote_image":
        t = (text or "").strip()
        return f"minimalist quote poster, warm paper texture background, centered typography, subtle grain. Quote theme: {t}"

    if kind == "infographic":
        t = (text or "").strip()
        return f"flat infographic illustration, 3-5 labeled sections, simple icons, clean grid layout, high contrast. Topic: {t}"

    if kind == "carousel_slide":
        t = (text or "").strip()
        ttl = (title or "").strip()
        return f"carousel slide design, bold header, clean layout, modern tech aesthetic. Title: {ttl}. Content: {t}"

    if kind == "twitter_style":
        t = (text or "").strip()
        return f"twitter-style text post image, white background, clean typography, lots of whitespace. Text: {t}"

    return "clean social media image"

