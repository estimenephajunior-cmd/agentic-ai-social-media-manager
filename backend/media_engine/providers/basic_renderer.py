from __future__ import annotations

import io
from typing import Tuple

from PIL import Image, ImageDraw

from backend.media_engine.providers.render_common import RenderResult, _default_font, _wrap_text


def render_carousel_slide(*, title: str | None, text: str, size: Tuple[int, int]) -> RenderResult:
    w, h = size
    img = Image.new("RGB", (w, h), color=(12, 18, 28))
    draw = ImageDraw.Draw(img)

    title_font = _default_font(46)
    body_font = _default_font(42)

    margin = int(w * 0.08)
    max_w = w - 2 * margin
    y = margin

    if title:
        draw.text((margin, y), title.strip(), font=title_font, fill=(240, 240, 240))
        y += 70

    lines = _wrap_text(draw, (text or "").strip(), body_font, max_w)
    for line in lines:
        draw.text((margin, y), line, font=body_font, fill=(240, 240, 240))
        y += 60

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return RenderResult(png_bytes=buf.getvalue(), prompt_used="render_carousel_slide")


def render_infographic(*, title: str | None, text: str, size: Tuple[int, int]) -> RenderResult:
    """
    Simple infographic-style layout: header + 3-5 blocks.
    """
    w, h = size
    img = Image.new("RGB", (w, h), color=(250, 250, 252))
    draw = ImageDraw.Draw(img)

    title_font = _default_font(48)
    body_font = _default_font(34)

    margin = int(w * 0.07)
    y = margin

    if title:
        draw.text((margin, y), title.strip(), font=title_font, fill=(10, 10, 10))
        y += 80

    raw = [p.strip() for p in (text or "").replace(";", "\n").splitlines() if p.strip()]
    blocks = raw[:5] if raw else [(text or "").strip()]

    box_w = w - 2 * margin
    box_h = int((h - y - margin) / max(1, len(blocks))) - 14
    cur_y = y
    for i, b in enumerate(blocks):
        x0 = margin
        x1 = margin + box_w
        y0 = cur_y
        y1 = cur_y + box_h
        draw.rounded_rectangle((x0, y0, x1, y1), radius=18, fill=(255, 255, 255), outline=(220, 220, 225), width=2)
        lines = _wrap_text(draw, b, body_font, box_w - 40)
        ty = y0 + 18
        for ln in lines[:4]:
            draw.text((x0 + 20, ty), ln, font=body_font, fill=(20, 20, 20))
            ty += 44
        cur_y = y1 + 14

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return RenderResult(png_bytes=buf.getvalue(), prompt_used="render_infographic")


def render_meme(
    *,
    top_text: str | None,
    bottom_text: str | None,
    text: str | None,
    size: Tuple[int, int],
) -> RenderResult:
    w, h = size
    img = Image.new("RGB", (w, h), color=(25, 25, 28))
    draw = ImageDraw.Draw(img)
    margin = int(w * 0.06)

    font = _default_font(64)
    small = _default_font(38)

    if top_text and top_text.strip():
        lines = _wrap_text(draw, top_text.strip().upper(), font, w - 2 * margin)
        y = margin
        for ln in lines[:3]:
            bbox = draw.textbbox((0, 0), ln, font=font)
            x = (w - bbox[2]) // 2
            draw.text((x, y), ln, font=font, fill=(255, 255, 255))
            y += bbox[3] + 10

    if bottom_text and bottom_text.strip():
        lines = _wrap_text(draw, bottom_text.strip().upper(), font, w - 2 * margin)
        total_h = sum(draw.textbbox((0, 0), ln, font=font)[3] + 10 for ln in lines[:3])
        y = h - margin - total_h
        for ln in lines[:3]:
            bbox = draw.textbbox((0, 0), ln, font=font)
            x = (w - bbox[2]) // 2
            draw.text((x, y), ln, font=font, fill=(255, 255, 255))
            y += bbox[3] + 10

    if text and text.strip() and not (top_text and bottom_text):
        lines = _wrap_text(draw, text.strip(), small, w - 2 * margin)
        y = h // 2
        for ln in lines[:6]:
            bbox = draw.textbbox((0, 0), ln, font=small)
            x = (w - bbox[2]) // 2
            draw.text((x, y), ln, font=small, fill=(220, 220, 220))
            y += bbox[3] + 8

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return RenderResult(png_bytes=buf.getvalue(), prompt_used="render_meme")

