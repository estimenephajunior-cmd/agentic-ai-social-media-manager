from __future__ import annotations

import io
from typing import Tuple

from PIL import Image, ImageDraw, ImageFilter

from backend.media_engine.providers.render_common import (
    RenderResult,
    _bundled_font,
    _bundled_font_bold,
    _wrap_text,
)


def render_quote_image_v2(
    *,
    text: str,
    attribution: str | None,
    size: Tuple[int, int],
    template: str | None,
    background: Image.Image | None,
) -> RenderResult:
    w, h = size
    tpl = (template or "quote_8_black_center").strip().lower()

    # Base canvas by template
    if tpl in {"quote_3_photo_bold_center", "quote_4_photo_bottom_center", "quote_6_sunset_serif"}:
        if background is None:
            bg = Image.new("RGB", (w, h), (20, 20, 20))
            gd = ImageDraw.Draw(bg)
            for yy in range(h):
                a = yy / max(1, h - 1)
                c = int(25 + 45 * a)
                gd.line((0, yy, w, yy), fill=(c, c, c))
            background = bg
        bg2 = background.convert("RGB").resize((w, h))
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 120))
        img = Image.alpha_composite(bg2.convert("RGBA"), overlay).convert("RGB")
    elif tpl == "quote_5_paper_angle":
        img = Image.new("RGB", (w, h), (20, 16, 12))
        paper_w = int(w * 0.82)
        paper_h = int(h * 0.78)
        paper = Image.new("RGB", (paper_w, paper_h), (244, 241, 232))
        pd = ImageDraw.Draw(paper)
        for yy in range(0, paper_h, 4):
            pd.line((0, yy, paper_w, yy), fill=(242, 238, 228))
        rotated = paper.rotate(-12, resample=Image.BICUBIC, expand=True, fillcolor=(20, 16, 12))
        shadow = Image.new("RGBA", rotated.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        sd.rectangle((10, 10, rotated.size[0] - 10, rotated.size[1] - 10), fill=(0, 0, 0, 110))
        shadow = shadow.filter(ImageFilter.GaussianBlur(18))
        base = img.convert("RGBA")
        px = (w - rotated.size[0]) // 2
        py = (h - rotated.size[1]) // 2
        base.alpha_composite(shadow, (px, py))
        base.alpha_composite(rotated.convert("RGBA"), (px, py))
        img = base.convert("RGB")
    elif tpl == "quote_7_handdrawn":
        img = Image.new("RGB", (w, h), (248, 246, 238))
        d = ImageDraw.Draw(img)
        d.rectangle((24, 24, w - 24, h - 24), outline=(220, 220, 220), width=4)
        for i in range(10):
            x = 60 + i * 26
            y = h - 120 + (i % 3) * 8
            d.ellipse((x, y, x + 10, y + 10), fill=(30, 140, 80))
        d.rounded_rectangle((54, 70, w - 54, h - 70), radius=26, outline=(220, 220, 220), width=2)
    else:
        # Flat templates
        img = Image.new("RGB", (w, h), (15, 15, 15) if tpl in {"quote_1_black_serif_big", "quote_8_black_center"} else (250, 250, 250))

    draw = ImageDraw.Draw(img)

    quote_text = (text or "").strip()
    quote_text = quote_text.replace("\u201c", "\"").replace("\u201d", "\"")
    quote_text = quote_text.replace("\u2019", "'").replace("\u2018", "'")
    quote_text = quote_text.strip().strip("\"")

    # Layout
    margin = int(w * 0.08)
    max_w = w - 2 * margin
    max_h = h - 2 * margin

    # Template-specific typography and positioning.
    if tpl == "quote_1_black_serif_big":
        font_key = "serif"
        fill = (245, 245, 245)
        align = "center"
        y_start = int(h * 0.28)
        lines = _wrap_text(draw, f"Be with someone that loves {quote_text}", _bundled_font(font_key, 54), int(max_w * 0.92))
        font = _bundled_font(font_key, 54)
    elif tpl == "quote_2_white_minimal_left":
        font_key = "sans"
        fill = (20, 20, 20)
        align = "left"
        y_start = int(h * 0.30)
        font = _bundled_font(font_key, 38)
        lines = _wrap_text(draw, quote_text, font, int(max_w * 0.70))
    elif tpl == "quote_3_photo_bold_center":
        font_key = "condensed"
        fill = (255, 255, 255)
        align = "center"
        y_start = int(h * 0.42)
        font = _bundled_font_bold(font_key, 62)
        lines = _wrap_text(draw, quote_text.upper(), font, int(max_w * 0.9))
    elif tpl == "quote_4_photo_bottom_center":
        font_key = "sans"
        fill = (245, 245, 245)
        align = "center"
        y_start = int(h * 0.62)
        font = _bundled_font_bold(font_key, 44)
        lines = _wrap_text(draw, quote_text.upper(), font, int(max_w * 0.86))
    elif tpl == "quote_5_paper_angle":
        font_key = "serif"
        fill = (10, 10, 10)
        align = "left"
        y_start = int(h * 0.24)
        font = _bundled_font(font_key, 52)
        lines = _wrap_text(draw, f"\"{quote_text}\"", font, int(max_w * 0.78))
    elif tpl == "quote_6_sunset_serif":
        font_key = "serif"
        fill = (245, 245, 245)
        align = "center"
        y_start = int(h * 0.26)
        font = _bundled_font(font_key, 46)
        lines = _wrap_text(draw, quote_text, font, int(max_w * 0.86))
    elif tpl == "quote_7_handdrawn":
        font_key = "hand"
        fill = (20, 40, 120)
        align = "center"
        y_start = int(h * 0.22)
        font = _bundled_font(font_key, 56)
        lines = _wrap_text(draw, quote_text, font, int(max_w * 0.78))
    elif tpl == "quote_9_white_center":
        font_key = "serif"
        fill = (10, 10, 10)
        align = "center"
        y_start = int(h * 0.36)
        font = _bundled_font(font_key, 52)
        lines = _wrap_text(draw, quote_text, font, int(max_w * 0.86))
    else:
        # quote_8_black_center fallback
        font_key = "serif"
        fill = (245, 245, 245)
        align = "center"
        y_start = int(h * 0.36)
        font = _bundled_font(font_key, 52)
        lines = _wrap_text(draw, quote_text, font, int(max_w * 0.86))

    # Draw text
    y = y_start
    line_gap = int(draw.textbbox((0, 0), "Ag", font=font)[3] * 0.28)
    for line in lines[:8]:
        bbox = draw.textbbox((0, 0), line, font=font)
        if align == "left":
            x = margin
        else:
            x = margin + max(0, (max_w - bbox[2]) // 2)
        draw.text((x, y), line, font=font, fill=fill)
        y += bbox[3] + line_gap
        if y > margin + max_h:
            break

    if attribution:
        attr = (attribution or "").strip()
        if attr:
            attr_font = _bundled_font("sans", 28)
            bbox = draw.textbbox((0, 0), attr, font=attr_font)
            dark_bg = img.getpixel((10, 10))[0] < 80
            draw.text(
                (w - margin - bbox[2], h - margin - bbox[3]),
                attr,
                font=attr_font,
                fill=(200, 200, 200) if dark_bg else (80, 80, 80),
            )

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return RenderResult(png_bytes=buf.getvalue(), prompt_used=f"render_quote_image:{tpl}")

