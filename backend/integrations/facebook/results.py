"""Validate transport and Graph responses before recording external side effects."""
from __future__ import annotations

import json
from typing import Any


class FacebookAPIError(RuntimeError):
    """Facebook explicitly rejected an operation (safe to show as failed)."""


class FacebookCredentialError(FacebookAPIError):
    """Graph rejected the token or session used for the operation."""


def decode_result(value: Any) -> Any:
    if isinstance(value, list):
        texts = [getattr(item, "text", None) for item in value]
        texts = [item for item in texts if isinstance(item, str)]
        if len(texts) == 1:
            try:
                value = json.loads(texts[0])
            except ValueError as exc:
                raise FacebookAPIError("Facebook returned an invalid MCP response") from exc
    if isinstance(value, dict) and set(value) == {"result"}:
        value = value["result"]
    if isinstance(value, dict) and value.get("ambiguous") is True:
        raise RuntimeError("Facebook transport outcome is unknown; check Facebook before retrying")
    if isinstance(value, dict) and (value.get("ok") is False or value.get("success") is False or value.get("error")):
        # Do not include request URLs/tokens in an API-facing exception.
        error = value.get("error") or {}
        code = error.get("code") if isinstance(error, dict) else None
        if code in (190, 102, "190", "102"):
            raise FacebookCredentialError("Facebook rejected the Page credential. Reconnect the Page.")
        code = code if isinstance(code, int) and not isinstance(code, bool) else "unknown"
        raise FacebookAPIError(f"Facebook rejected the operation (code={code})")
    if value is False or value is None:
        raise FacebookAPIError("Facebook returned no successful result")
    return value


def require_object_id(value: Any) -> str:
    value = decode_result(value)
    if isinstance(value, dict):
        for key in ("post_id", "postId", "id", "comment_id", "commentId", "story_id"):
            if value.get(key):
                return str(value[key])
    raise RuntimeError("Facebook response missing an object id; reconcile before retrying")
