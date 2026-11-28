from __future__ import annotations

from typing import Any


def pick_text_post_template(template_mix: dict[str, Any] | None) -> str:
    """
    Pick for *feed text posts*.

    Important product decision:
    - Facebook feed "text posts" must remain text-only (no auto-rendering into an image card).
    - Twitter-style templates are image templates (quote/image posts) and a story snapshot style.

    We keep this function for backward compatibility (existing agents may have template_mix configured),
    but it always returns "text_only".
    """
    _ = template_mix
    return "text_only"


def pick_quote_template(template_mix: dict[str, Any] | None) -> str:
    # Backward compatible import point for callers.
    from backend.media_engine.quote_templates import pick_quote_template as _pick

    return _pick(template_mix)
