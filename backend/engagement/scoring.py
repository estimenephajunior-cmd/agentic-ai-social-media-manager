from __future__ import annotations


LIKES_WEIGHT = 1
COMMENTS_WEIGHT = 2
SHARES_WEIGHT = 3


def engagement_points(*, likes: int, comments: int, shares: int) -> int:
    """
    Module 7 engagement scoring:
    likes*1 + comments*2 + shares*3
    """
    return int(likes) * LIKES_WEIGHT + int(comments) * COMMENTS_WEIGHT + int(shares) * SHARES_WEIGHT

