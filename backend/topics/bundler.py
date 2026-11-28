from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from backend.models.topic import Topic


_STOP = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "into",
    "over",
    "under",
    "after",
    "before",
    "when",
    "while",
    "what",
    "why",
    "how",
    "are",
    "was",
    "were",
    "will",
    "would",
    "could",
    "should",
    "about",
    "ahead",
    "vs",
    "v",
    "as",
    "at",
    "in",
    "on",
    "of",
    "to",
    "a",
    "an",
    "is",
    "it",
    "its",
    "they",
    "their",
    "them",
    "you",
    "your",
    "we",
    "our",
    "i",
}


def _tokens(title: str) -> set[str]:
    if not title:
        return set()
    words = re.findall(r"[A-Za-z0-9]{3,}", title.lower())
    return {w for w in words if w not in _STOP}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter <= 0:
        return 0.0
    union = len(a | b)
    return float(inter) / float(union) if union else 0.0


@dataclass(frozen=True)
class TopicBundle:
    selected: list[Topic]
    released: list[Topic]
    bundle_text: str


def build_bundle(
    topics: Iterable[Topic],
    *,
    max_selected: int = 4,
    min_similarity: float = 0.24,
) -> TopicBundle:
    """
    Pick a small related cluster of topics that can be merged into one post.

    Strategy:
    - Use the newest item as an anchor.
    - Pull in up to `max_selected-1` other items that are similar to the anchor
      (simple Jaccard on title tokens).
    - If we can't find any similar items, just return the anchor.

    Returns:
    - selected: topics to keep claimed (to be marked used after we create the post)
    - released: topics we should put back to 'new' immediately
    - bundle_text: a structured string to feed into the LLM as the "topic"
    """
    rows = [t for t in topics if t and str(t.title or "").strip()]
    if not rows:
        return TopicBundle(selected=[], released=[], bundle_text="")

    rows.sort(
        key=lambda t: (
            t.published_at or datetime.min.replace(tzinfo=getattr(t.created_at, "tzinfo", None)),
            t.id,
        ),
        reverse=True,
    )

    anchor = rows[0]
    a_tok = _tokens(anchor.title)

    picked: list[Topic] = [anchor]
    for t in rows[1:]:
        if len(picked) >= max_selected:
            break
        sim = _jaccard(a_tok, _tokens(t.title))
        if sim >= min_similarity:
            picked.append(t)

    picked_ids = {t.id for t in picked}
    released = [t for t in rows if t.id not in picked_ids]

    lines: list[str] = []
    for t in picked:
        link = f" ({t.url})" if t.url else ""
        lines.append(f"- {t.title}{link}")

    bundle = (
        "You are writing ONE Facebook post using the related headlines below.\n"
        "If they connect, merge them naturally. If they don't connect, focus on the most important one.\n"
        "Headlines:\n"
        + "\n".join(lines)
    )

    return TopicBundle(selected=picked, released=released, bundle_text=bundle)

