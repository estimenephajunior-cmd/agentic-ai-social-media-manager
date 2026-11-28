from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests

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
        "access_token": user_access_token,
        "fields": "id,name,access_token",
        "limit": limit,
    }

    pages: list[FacebookManagedPage] = []
    after: str | None = None
    for _ in range(25):  # hard safety cap for pagination
        if after:
            params["after"] = after
        resp = requests.get(url, params=params, timeout=30)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(f"Facebook Graph non-JSON response: {resp.status_code} {resp.text[:2000]}")

        if resp.status_code >= 400:
            raise RuntimeError(f"Facebook Graph error: {resp.status_code} {data}")

        for item in data.get("data", []) or []:
            pages.append(
                FacebookManagedPage(
                    page_id=str(item.get("id") or ""),
                    name=item.get("name"),
                    page_access_token=item.get("access_token"),
                )
            )

        paging = data.get("paging") or {}
        cursors = paging.get("cursors") or {}
        after = cursors.get("after")
        if not after:
            break

    # Filter out any malformed entries.
    pages = [p for p in pages if p.page_id]
    return pages

