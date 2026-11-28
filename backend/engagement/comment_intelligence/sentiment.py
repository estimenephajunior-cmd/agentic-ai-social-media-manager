from __future__ import annotations

from typing import Literal

CommentCategory = Literal["positive", "question", "complaint", "spam"]


def classify_comment(text: str) -> CommentCategory:
    """
    MVP sentiment classifier.

    We keep this conservative and transparent. Module 6 can later upgrade to an LLM classifier.
    """
    t = (text or "").strip().lower()
    if not t:
        return "spam"

    spam_markers = [
        "buy now",
        "free",
        "giveaway",
        "click",
        "dm me",
        "whatsapp",
        "telegram",
        "http://",
        "https://",
    ]
    if any(m in t for m in spam_markers):
        return "spam"

    question_markers = ["?", "how", "what", "why", "when", "where", "help", "explain"]
    if "?" in t or any(t.startswith(w + " ") for w in question_markers) or any(f" {w} " in t for w in question_markers):
        return "question"

    complaint_markers = [
        "wrong",
        "not true",
        "fake",
        "scam",
        "terrible",
        "awful",
        "bad",
        "hate",
        "misleading",
    ]
    if any(m in t for m in complaint_markers):
        return "complaint"

    return "positive"

