from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from PIL import ImageDraw, ImageFont

_FONT_DIR = Path(__file__).resolve().parent / "fonts"
_BUNDLED_FONTS = {
    "serif": "PlayfairDisplay.ttf",
    "sans": "Montserrat.ttf",
    "condensed": "Oswald.ttf",
    "hand": "Caveat.ttf",
}


def _default_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    # Pillow on Windows/Linux typically has a default bitmap font available.
    try:
        # Prefer modern UI fonts when available, then fall back.
        for fname in ["segoeui.ttf", "arial.ttf", "calibri.ttf"]:
            try:
                return ImageFont.truetype(fname, size=size)
            except Exception:
                continue
    except Exception:
        return ImageFont.load_default()
    return ImageFont.load_default()


def _default_font_bold(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        for fname in ["segoeuib.ttf", "arialbd.ttf", "calibrib.ttf", "arial.ttf"]:
            try:
                return ImageFont.truetype(fname, size=size)
            except Exception:
                continue
    except Exception:
        return ImageFont.load_default()
    return ImageFont.load_default()


def _bundled_font(key: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fname = _BUNDLED_FONTS.get(key)
    if fname:
        path = _FONT_DIR / fname
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size)
            except Exception:
                pass
    return _default_font(size)


def _bundled_font_bold(key: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    # We bundle variable fonts; emulate "bold" via stroke/outline when needed.
    return _bundled_font(key, size)


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = re.split(r"\s+", (text or "").strip())
    lines: list[str] = []
    current: list[str] = []
    for w in words:
        if not w:
            continue
        trial = " ".join(current + [w]).strip()
        if not trial:
            continue
        bbox = draw.textbbox((0, 0), trial, font=font)
        if bbox[2] <= max_width:
            current.append(w)
        else:
            if current:
                lines.append(" ".join(current))
            current = [w]
    if current:
        lines.append(" ".join(current))
    return lines


@dataclass(frozen=True)
class RenderResult:
    png_bytes: bytes
    prompt_used: str

