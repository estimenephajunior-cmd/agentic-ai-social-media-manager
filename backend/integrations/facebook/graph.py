from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

import requests
from backend.security.http import safe_get

from config.settings import settings


@dataclass(frozen=True)
class FacebookManagedPage:
    page_id: str
    name: str | None
    page_access_token: str | None


def _graph_base() -> str:
    version = (getattr(settings, "facebook_graph_api_version", None) or "v23.0").strip()
    if not version.startswith("v"):
        version = f"v{version}"
    return f"https://graph.facebook.com/{version}"


def list_managed_pages(*, user_access_token: str, limit: int = 100) -> list[FacebookManagedPage]:
    """
    Discover Facebook Pages a user can manage using a user access token.

    Note: This requires the token to have the right permissions (commonly pages_show_list)
    and for the user to actually have a Page role.
    """
    if not user_access_token or not user_access_token.strip():
        raise RuntimeError("user_access_token is required")

    url = f"{_graph_base()}/me/accounts"
    params: dict[str, Any] = {
        "fields": "id,name,access_token",
        "limit": limit,
    }

    pages: list[FacebookManagedPage] = []
    after: str | None = None
    deadline = time.monotonic() + 45
    seen_cursors: set[str] = set()
    from urllib.parse import urlencode
    for _ in range(20):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('Facebook Page discovery timed out. Try again shortly.')
        if after:
            params["after"] = after
        try:
            resp = safe_get(f'{url}?{urlencode(params)}', headers={'Authorization': f'Bearer {user_access_token.strip()}'},
                            allowed_hosts={'graph.facebook.com'}, max_bytes=2 * 1024 * 1024, timeout=remaining)
        except (requests.RequestException, RuntimeError):
            raise RuntimeError('Could not reach Facebook Page discovery. Check the connection and try again.') from None
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError('Facebook returned an invalid Page discovery response.') from None

        if not isinstance(data, dict) or resp.status_code >= 400 or data.get('error'):
            raise RuntimeError('Facebook rejected Page discovery. Check the user token and Page permissions.')

        for item in data.get("data", []) or []:
            if not isinstance(item, dict) or not str(item.get('id', '')).isdigit():
                continue
            pages.append(
                FacebookManagedPage(
                    page_id=str(item.get("id") or ""),
                    name=item.get("name"),
                    page_access_token=item.get("access_token"),
                )
            )

        paging = data.get("paging") or {}
        cursors = paging.get("cursors") or {}
        after = cursors.get("after") if paging.get('next') else None
        if not isinstance(after, str) or not after or after in seen_cursors:
            break
        seen_cursors.add(after)

    # Filter out any malformed entries.
    pages = [p for p in pages if p.page_id]
    return pages

