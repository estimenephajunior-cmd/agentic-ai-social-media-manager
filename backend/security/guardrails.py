from __future__ import annotations

import re
from urllib.parse import urlparse


_URL_RE = re.compile(r"(https?://[^\s)]+)", re.IGNORECASE)


def validate_post(*, text: str, guardrails: dict) -> list[str]:
    """
    Minimal guardrails (MVP):
    - forbidden_words: list[str]
    - banned_phrases: list[str] (optional; style/brand safety)
    - allow_domains: list[str] (if provided, any URL domains must be in allowlist)
    """
    issues: list[str] = []
    g = guardrails or {}

    forbidden = g.get("forbidden_words") or g.get("forbidden") or []
    if isinstance(forbidden, str):
        forbidden = [w.strip() for w in forbidden.split(",") if w.strip()]
    if isinstance(forbidden, list):
        t = text.lower()
        for w in forbidden:
            ww = str(w).strip().lower()
            if ww and ww in t:
                issues.append(f"forbidden_word:{ww}")

    banned_phrases = g.get("banned_phrases") or g.get("disallowed_phrases") or []
    if isinstance(banned_phrases, str):
        banned_phrases = [p.strip() for p in banned_phrases.split(",") if p.strip()]
    if isinstance(banned_phrases, list):
        t = text.lower()
        for p in banned_phrases:
            pp = str(p).strip().lower()
            if pp and pp in t:
                issues.append(f"banned_phrase:{pp}")

    allow_domains = g.get("allow_domains") or g.get("domain_allowlist") or None
    if isinstance(allow_domains, str):
        allow_domains = [d.strip().lower() for d in allow_domains.split(",") if d.strip()]
    if isinstance(allow_domains, list) and allow_domains:
        for m in _URL_RE.findall(text or ""):
            try:
                host = (urlparse(m).hostname or "").lower()
            except Exception:
                host = ""
            if not host:
                continue
            if host not in allow_domains:
                issues.append(f"domain_not_allowed:{host}")

    return issues
