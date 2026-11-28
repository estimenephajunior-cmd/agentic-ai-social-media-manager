from __future__ import annotations

import hashlib
from dataclasses import dataclass

from backend.engagement.comment_intelligence.sentiment import CommentCategory


@dataclass(frozen=True)
class ReplyContext:
    agent_name: str
    personality: str
    tone: str
    writing_style: str
    engagement_style: str


def _stable_pick(options: list[str], *, seed_text: str) -> str:
    if not options:
        return ""
    h = hashlib.sha256(seed_text.encode("utf-8", errors="ignore")).digest()
    idx = int.from_bytes(h[:4], "big") % len(options)
    return options[idx]


def generate_reply_template(category: CommentCategory, comment_text: str, ctx: ReplyContext | None = None) -> str:
    """
    Safe baseline replies (no LLM).

    These are intentionally short and human, and avoid the most common "AI-ish" openers.
    They are deterministic per comment_text to avoid obvious repetition across threads.
    """
    if category == "spam":
        return ""  # we don't reply to spam

    if category == "question":
        options = [
            "Quick question: what's the goal here?",
            "What are you trying to do exactly?",
            "I can help, but what's the end goal?",
            "Got you. What's the context?",
        ]
        return _stable_pick(options, seed_text=f"q::{comment_text}")

    if category == "complaint":
        options = [
            "Fair. What part are you disagreeing with?",
            "Alright, what part feels off to you?",
            "Say more, what exactly do you disagree with?",
            "I hear you. Which part are you pushing back on?",
        ]
        return _stable_pick(options, seed_text=f"c::{comment_text}")

    # Positive / default
    base_options = [
        "Appreciate it.",
        "Love that.",
        "Thank you.",
        "Glad you said that.",
    ]
    base = _stable_pick(base_options, seed_text=f"p::{comment_text}")

    followup_options = [
        "What made you think of that?",
        "You been dealing with this too?",
        "Anything you'd add?",
        "What's your experience been like?",
    ]
    follow = _stable_pick(followup_options, seed_text=f"p2::{comment_text}")

    # If the agent is explicitly community/chatty, add a follow-up. Otherwise keep it tight.
    if ctx and (ctx.engagement_style or "").lower().strip() in {"chatty", "community", "discussion", "engaging"}:
        return f"{base} {follow}"
    return base

