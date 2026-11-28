from __future__ import annotations

import random
import re
from typing import Iterable


_TAG_RE = re.compile(r"#([A-Za-z0-9_]{2,64})")


def _normalize_tag(x: str) -> str | None:
    if not x:
        return None
    t = x.strip()
    if not t:
        return None
    if not t.startswith("#"):
        t = "#" + t
    # Strip trailing punctuation/spaces.
    t = t.strip().rstrip(".,;:!?)\"]}'")
    # Keep only the first token if user pasted a phrase.
    t = t.split()[0]
    # Validate.
    m = _TAG_RE.match(t)
    if not m:
        return None
    return "#" + m.group(1)


def extract_hashtags(text: str) -> list[str]:
    if not text:
        return []
    return ["#" + m.group(1) for m in _TAG_RE.finditer(text)]


def hashtags_from_topic(topic: str, *, limit: int = 3) -> list[str]:
    """
    Lightweight "trend-ish" hashtags from a topic title.
    We can't reliably query Facebook trends, so we derive tags from the topic itself.
    """
    if not topic:
        return []
    words = re.findall(r"[A-Za-z0-9]{3,20}", topic)
    # Prefer longer/meaningful tokens.
    words = [w for w in words if not w.isdigit()]
    scored = sorted(words, key=lambda w: (-len(w), w.lower()))
    out: list[str] = []
    seen: set[str] = set()
    for w in scored:
        tag = _normalize_tag(w)
        if not tag:
            continue
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(tag)
        if len(out) >= max(0, int(limit)):
            break
    return out


def apply_hashtag_strategy(
    *,
    content: str,
    suggested_hashtags: Iterable[str] | None,
    permanent_hashtags: Iterable[str] | None,
    hashtag_bank: Iterable[str] | None,
    hashtags_per_post: int | None,
    hashtags_strategy: str | None,
    topic: str | None = None,
) -> str:
    """
    Append hashtags to the post content.

    - permanent hashtags always included
    - suggested hashtags (LLM) included next
    - topic-derived hashtags included as a fallback
    - bank hashtags used to fill the remaining slots
    """
    base = (content or "").rstrip()
    if not base:
        return base

    existing = {t.lower() for t in extract_hashtags(base)}

    perm = [_normalize_tag(str(x)) for x in (permanent_hashtags or [])]
    perm = [t for t in perm if t and t.lower() not in existing]
    for t in perm:
        existing.add(t.lower())

    # Decide how many non-permanent tags to include.
    n = None
    try:
        if hashtags_per_post is not None:
            n = int(hashtags_per_post)
    except Exception:
        n = None
    if n is None:
        s = (hashtags_strategy or "").strip().lower()
        if s in {"heavy", "aggressive"}:
            n = 10
        elif s in {"medium", "balanced"}:
            n = 6
        elif s in {"light", "minimal"}:
            n = 3
        else:
            n = 4
    n = max(0, min(int(n), 20))

    picked: list[str] = []

    for x in (suggested_hashtags or []):
        tag = _normalize_tag(str(x))
        if not tag:
            continue
        key = tag.lower()
        if key in existing:
            continue
        existing.add(key)
        picked.append(tag)
        if len(picked) >= n:
            break

    if len(picked) < n and topic:
        for tag in hashtags_from_topic(topic, limit=max(0, n - len(picked))):
            key = tag.lower()
            if key in existing:
                continue
            existing.add(key)
            picked.append(tag)
            if len(picked) >= n:
                break

    if len(picked) < n:
        bank = [_normalize_tag(str(x)) for x in (hashtag_bank or [])]
        bank = [t for t in bank if t and t.lower() not in existing]
        random.shuffle(bank)
        for tag in bank:
            existing.add(tag.lower())
            picked.append(tag)
            if len(picked) >= n:
                break

    final_tags = [t for t in (perm + picked) if t]
    if not final_tags:
        return base

    # Put hashtags on their own line for readability.
    tag_line = " ".join(final_tags)
    return base + "\n\n" + tag_line

