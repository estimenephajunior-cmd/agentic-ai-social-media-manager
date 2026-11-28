from __future__ import annotations

import re
import time
from html.parser import HTMLParser
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import urljoin, urlsplit, urlunsplit

import feedparser
import requests
from backend.security.http import safe_get


COMMON_SUFFIXES = [
    "/feed",
    "/feed/",
    "/feed.xml",
    "/rss",
    "/rss/",
    "/rss.xml",
    "/rss2/",
    "/atom",
    "/atom.xml",
    "/news/rss/",
    "/rss/latest",
    "/index.xml",
    "/feeds/posts/default",
]


def _normalize_url(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if not re.match(r"^https?://", s, re.I):
        s = "https://" + s.lstrip("/")
    parts = urlsplit(s)
    # Lowercase scheme/host; keep path/query as-is.
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, parts.fragment))


def _parent_paths(url: str) -> list[str]:
    parts = urlsplit(url)
    path = parts.path or "/"
    # Remove filename-ish segments when present.
    path = re.sub(r"/[^/]+\.(html|htm|php|aspx|jsp|json)$", "/", path, flags=re.I)
    # Parent directory (section).
    parent = re.sub(r"/[^/]+/?$", "/", path)
    bases = []
    for p in {path, parent, "/"}:
        bases.append(urlunsplit((parts.scheme, parts.netloc, p, "", "")))
    # Keep original URL too (might already be a feed).
    bases.insert(0, urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, "")))
    # Deduplicate, preserve order.
    out: list[str] = []
    for b in bases:
        if b not in out:
            out.append(b)
    return out


def _extract_feed_links_from_html(html: str, base_url: str) -> list[str]:
    """
    Minimal HTML parsing: look for <link rel="alternate" type="application/rss+xml|application/atom+xml" href="...">
    """
    if not html:
        return []
    links: list[str] = []
    class FeedLinks(HTMLParser):
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if (tag.lower() == "link" and "alternate" in (a.get("rel") or "").lower().split()
                    and (a.get("type") or "").lower() in {"application/rss+xml", "application/atom+xml"}
                    and a.get("href")):
                links.append(urljoin(base_url, a["href"]))
    FeedLinks().feed(html)
    # Dedup preserving order
    out: list[str] = []
    for u in links:
        if u not in out:
            out.append(u)
    return out


@dataclass(frozen=True)
class FeedCandidate:
    url: str
    entries: int
    title: str | None = None


def _score(parsed) -> int:
    # Prefer actual entries.
    n = len(getattr(parsed, "entries", []) or [])
    # Some feeds might be empty but still valid; count metadata slightly.
    if n == 0 and getattr(parsed, "feed", None):
        try:
            if getattr(parsed.feed, "title", None):
                return 1
        except Exception:
            pass
    return n


def _try_parse(url: str) -> FeedCandidate | None:
    try:
        response = safe_get(url, timeout=5, max_bytes=2 * 1024 * 1024)
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
    except Exception:
        return None
    n = _score(parsed)
    if n <= 0:
        return None
    title = None
    try:
        title = str(getattr(parsed.feed, "title", "") or "").strip() or None
    except Exception:
        title = None
    return FeedCandidate(url=url, entries=n, title=title)


def discover_feeds(input_url: str, *, max_candidates: int = 12) -> tuple[str, list[FeedCandidate]]:
    """
    Given a URL (site, section, or a feed URL), attempt to discover working RSS/Atom feeds.
    """
    normalized = _normalize_url(input_url)
    if not normalized:
        return "", []

    candidates: list[str] = []

    # 1) Try the URL itself first.
    candidates.append(normalized)

    # 2) Try common suffixes for the URL's parent paths.
    for base in _parent_paths(normalized):
        for suf in COMMON_SUFFIXES:
            candidates.append(urljoin(base.rstrip("/") + "/", suf.lstrip("/")))

    # 3) If the URL looks like HTML, fetch and extract <link rel="alternate"> feed URLs.
    try:
        resp = safe_get(normalized, timeout=5, max_bytes=2 * 1024 * 1024,
                        headers={"user-agent": "AgenticAI/1.0 (+RSS discovery)"})
        ct = str(resp.headers.get("content-type") or "").lower()
        if "text/html" in ct or "<html" in (resp.text[:500].lower() if resp.text else ""):
            for u in _extract_feed_links_from_html(resp.text or "", normalized):
                candidates.insert(1, _normalize_url(u))
    except Exception:
        pass

    # Dedup preserving order.
    uniq: list[str] = []
    for u in candidates:
        if u and u not in uniq:
            uniq.append(u)

    found: list[FeedCandidate] = []
    deadline = time.monotonic() + 30
    for u in uniq[:16]:
        if time.monotonic() >= deadline:
            break
        c = _try_parse(u)
        if c:
            found.append(c)
        if len(found) >= max_candidates:
            break

    # Sort by entries desc, then URL length asc (prefer canonical shorter feeds).
    found.sort(key=lambda x: (-int(x.entries or 0), len(x.url)))
    return normalized, found


def pick_best_feed(cands: Iterable[FeedCandidate]) -> str | None:
    best = None
    best_score = -1
    for c in cands:
        s = int(c.entries or 0)
        if s > best_score:
            best = c.url
            best_score = s
    return best

