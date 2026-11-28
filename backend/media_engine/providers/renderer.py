from __future__ import annotations

from typing import Tuple

from PIL import Image

from backend.media_engine.providers.basic_renderer import render_carousel_slide, render_infographic, render_meme
from backend.media_engine.providers.quote_renderer import render_quote_image_v2
from backend.media_engine.providers.render_common import RenderResult
from backend.media_engine.providers.twitter_renderer import render_twitter_style_v4


class PillowRenderer:
    """
    Facade renderer used by MediaGenerationEngine.

    The actual implementations live in smaller modules:
    - quote_renderer.py
    - twitter_renderer.py
    - basic_renderer.py
    - render_common.py (fonts + wrap + RenderResult)
    """

    name = "render"

    def render_quote_image(
        self,
        *,
        text: str,
        attribution: str | None,
        size: Tuple[int, int],
        template: str | None = None,
        background: Image.Image | None = None,
    ) -> RenderResult:
        return render_quote_image_v2(text=text, attribution=attribution, size=size, template=template, background=background)

    def render_twitter_style(
        self,
        *,
        text: str,
        title: str | None,
        display_name: str | None = None,
        handle: str | None = None,
        verified: bool | None = None,
        template: str | None = None,
        timestamp_text: str | None = None,
        size: Tuple[int, int],
    ) -> RenderResult:
        return render_twitter_style_v4(
            text=text,
            title=title,
            display_name=display_name,
            handle=handle,
            verified=verified,
            template=template,
            timestamp_text=timestamp_text,
            size=size,
        )

    def render_carousel_slide(self, *, title: str | None, text: str, size: Tuple[int, int]) -> RenderResult:
        return render_carousel_slide(title=title, text=text, size=size)

    def render_infographic(self, *, title: str | None, text: str, size: Tuple[int, int]) -> RenderResult:
        return render_infographic(title=title, text=text, size=size)

    def render_meme(
        self,
        *,
        top_text: str | None,
        bottom_text: str | None,
        text: str | None,
        size: Tuple[int, int],
    ) -> RenderResult:
        return render_meme(top_text=top_text, bottom_text=bottom_text, text=text, size=size)


__all__ = ["PillowRenderer", "RenderResult"]

