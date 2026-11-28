from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from config.settings import settings
from backend.security.http import public_destination, safe_get


@dataclass(frozen=True)
class CaptureResult:
    rel_path: str  # relative to media_local_dir
    url: str  # served via /media-files


def _validate_url(url: str) -> None:
    if not url or not url.strip():
        raise ValueError("url is required")
    u = url.strip()
    if len(u) > 2000:
        raise ValueError("url too long")
    parsed = urlparse(u)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http/https URLs are allowed")
    if not parsed.netloc:
        raise ValueError("Invalid URL")
    public_destination(u)


def capture_screenshot(
    *,
    url: str,
    agent_id: int,
    full_page: bool = True,
    wait_ms: int = 1200,
    viewport_width: int = 1280,
    viewport_height: int = 720,
) -> CaptureResult:
    """
    Capture a screenshot of a URL using Playwright.

    This is intentionally limited to read-only actions (navigate + screenshot) so the platform can
    support previews, audits, and human-in-the-loop workflows without risky automation.
    """
    _validate_url(url)

    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except Exception as e:
        raise RuntimeError(
            "Playwright is not installed. Install backend deps and run: python -m playwright install chromium"
        ) from e

    media_dir = Path(settings.media_local_dir)
    out_dir = media_dir / "screenshots" / f"agent_{agent_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"capture_{ts}_{uuid4().hex}.png"
    out_path = out_dir / filename

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(viewport={"width": int(viewport_width), "height": int(viewport_height)},
                                          service_workers="block", java_script_enabled=False)
            def fetch_public(route):
                # Fetch all documents, redirects, and subresources through the same
                # DNS-pinned transport; Chromium must not resolve untrusted hosts.
                try:
                    if route.request.method != "GET":
                        route.abort()
                        return
                    response = safe_get(route.request.url, timeout=10, max_bytes=8 * 1024 * 1024)
                    headers = {k: v for k, v in response.headers.items()
                               if k.lower() not in {"content-encoding", "content-length", "transfer-encoding", "connection"}}
                    route.fulfill(status=response.status_code, headers=headers, body=response.content)
                except Exception:
                    route.abort()
            # Context routing also covers the first navigation of popups and
            # frames. JavaScript is disabled to block non-HTTP channels such as
            # WebRTC; captures deliberately show the server-rendered page.
            context.route("**/*", fetch_public)
            context.route_web_socket("**/*", lambda ws: ws.close())
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            if wait_ms and int(wait_ms) > 0:
                page.wait_for_timeout(int(wait_ms))
            page.screenshot(path=str(out_path), full_page=bool(full_page))
        finally:
            try:
                browser.close()
            except Exception:
                pass

    rel = str(out_path.relative_to(media_dir)).replace("\\", "/")
    return CaptureResult(rel_path=rel, url=f"/media-files/{rel}")

