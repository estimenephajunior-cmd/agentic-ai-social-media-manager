from __future__ import annotations

import json
import mimetypes
from pathlib import Path
import sys
from urllib.parse import urlparse

from config.settings import settings

from backend.integrations.facebook.mcp_client import FacebookMCPClient, FacebookMCPConfig
from backend.models.page import Page
from backend.security.crypto import decrypt_token
from backend.integrations.facebook.results import decode_result, require_object_id


def _is_local_media_url(url: str) -> bool:
    from backend.security.media import private_key
    return private_key(url) is not None


def _legacy_is_local_media_url(url: str) -> bool:
    u = (url or "").strip()
    if not u:
        return False
    if u.startswith("/media-files/"):
        return True
    p = urlparse(u)
    if p.scheme in {"http", "https"} and (p.hostname in {"localhost", "127.0.0.1"}):
        return (p.path or "").startswith("/media-files/")
    return False


def _read_local_media_bytes(url: str) -> tuple[bytes, str]:
    from backend.security.media import private_key, read_media
    key = private_key(url)
    if key is None:
        raise RuntimeError('Not a private media URL')
    return read_media(key)


def _legacy_read_local_media_bytes(url: str) -> tuple[bytes, str]:
    u = (url or "").strip()
    p = urlparse(u)
    path = p.path if p.scheme in {"http", "https"} else u
    if not path.startswith("/media-files/"):
        raise RuntimeError("Not a local media-files URL")
    rel = path.removeprefix("/media-files/").lstrip("/").replace("\\", "/").replace("..", "_")
    fs_path = (Path(settings.media_local_dir) / rel).resolve()
    root = Path(settings.media_local_dir).resolve()
    if root not in fs_path.parents and fs_path != root:
        raise RuntimeError("Invalid media path")
    data = fs_path.read_bytes()
    mime = mimetypes.guess_type(str(fs_path))[0] or "application/octet-stream"
    if mime == "application/octet-stream":
        # Best effort: default to PNG for images; Facebook accepts common image types.
        mime = "image/png"
    return data, mime


async def _graph_post_photo_bytes(*, page: Page, image_bytes: bytes, mime_type: str, caption: str) -> dict:
    """
    Upload a photo directly to Facebook Graph API using multipart upload.
    This avoids the need for a publicly reachable image_url.
    """
    import anyio
    import requests

    access_token = decrypt_token(page.access_token)
    version = (settings.facebook_graph_api_version or "v23.0").strip()
    url = f"https://graph.facebook.com/{version}/{page.page_id}/photos"

    def _do() -> dict:
        resp = requests.post(
            url,
            data={"caption": caption, "published": "true", "access_token": access_token},
            files={"source": ("image", image_bytes, mime_type)},
            timeout=90,
        )
        try:
            j = resp.json()
        except ValueError:
            raise RuntimeError(f"Facebook Graph non-JSON response: {resp.status_code} {resp.text[:2000]}")
        j = decode_result(j)
        if resp.status_code >= 400:
            raise RuntimeError("Facebook photo upload failed")
        return decode_result(j)

    return await anyio.to_thread.run_sync(_do)


async def _graph_upload_photo_unpublished(
    *,
    page: Page,
    image_bytes: bytes | None = None,
    mime_type: str | None = None,
    image_url: str | None = None,
) -> str:
    """
    Create an unpublished photo object on the Page, returning its photo id.

    This is used as an input to Page Stories API endpoints (photo_stories).
    """
    import anyio
    import requests

    if not image_bytes and not image_url:
        raise RuntimeError("Must provide image_bytes or image_url")

    access_token = decrypt_token(page.access_token)
    version = (settings.facebook_graph_api_version or "v23.0").strip()
    url = f"https://graph.facebook.com/{version}/{page.page_id}/photos"

    def _do() -> str:
        data = {"published": "false", "access_token": access_token}
        files = None
        if image_url:
            data["url"] = image_url
        else:
            assert image_bytes is not None
            files = {"source": ("image", image_bytes, mime_type or "image/png")}

        resp = requests.post(url, data=data, files=files, timeout=90)
        try:
            j = resp.json()
        except ValueError:
            raise RuntimeError(f"Facebook Graph non-JSON response: {resp.status_code} {resp.text[:2000]}")
        j = decode_result(j)
        if resp.status_code >= 400:
            raise RuntimeError("Facebook unpublished photo upload failed")
        j = decode_result(j)
        pid = j.get("id")
        if not pid:
            raise RuntimeError(f"Facebook Graph create unpublished photo missing id: {j}")
        return str(pid)

    return await anyio.to_thread.run_sync(_do)


async def _graph_create_photo_story(*, page: Page, photo_id: str) -> dict:
    """
    Create a Page story from an existing photo id.

    Endpoint is part of the "Page Stories API" (photo_stories).
    """
    import anyio
    import requests

    access_token = decrypt_token(page.access_token)
    version = (settings.facebook_graph_api_version or "v23.0").strip()
    url = f"https://graph.facebook.com/{version}/{page.page_id}/photo_stories"

    def _is_transient_error(j: dict) -> bool:
        # Graph sometimes returns transient OAuthException code=2 / "Service temporarily unavailable".
        err = j.get("error") if isinstance(j, dict) else None
        if not isinstance(err, dict):
            return False
        try:
            code = int(err.get("code") or 0)
        except Exception:
            code = 0
        msg = str(err.get("message") or "").lower()
        return code == 2 or ("temporarily unavailable" in msg)

    def _do() -> dict:
        last_j: dict | None = None
        last_status: int | None = None
        for attempt in range(4):
            resp = requests.post(url, data={"photo_id": photo_id, "access_token": access_token}, timeout=90)
            last_status = resp.status_code
            try:
                j = resp.json()
            except ValueError:
                raise RuntimeError(f"Facebook Graph non-JSON response: {resp.status_code} {resp.text[:2000]}")
            last_j = j if isinstance(j, dict) else {"data": j}
            if resp.status_code < 400:
                return decode_result(last_j)
            if _is_transient_error(last_j) and attempt < 3:
                import time

                time.sleep(1.5 * (attempt + 1))
                continue
            decode_result(last_j)
            raise RuntimeError("Facebook Story creation failed")
        raise RuntimeError(f"Facebook Graph create photo story error: {last_status} {last_j}")

    return await anyio.to_thread.run_sync(_do)


async def _graph_create_comment(*, page: Page, object_id: str, message: str) -> dict:
    import anyio
    import requests

    access_token = decrypt_token(page.access_token)
    version = (settings.facebook_graph_api_version or "v23.0").strip()
    url = f"https://graph.facebook.com/{version}/{object_id}/comments"

    def _do() -> dict:
        resp = requests.post(url, data={"message": message, "access_token": access_token}, timeout=60)
        try:
            j = resp.json()
        except ValueError:
            raise RuntimeError(f"Facebook Graph non-JSON response: {resp.status_code} {resp.text[:2000]}")
        j = decode_result(j)
        if resp.status_code >= 400:
            raise RuntimeError("Facebook comment creation failed")
        return decode_result(j)

    return await anyio.to_thread.run_sync(_do)


class FacebookHybridClient:
    """
    Uses MCP tools for most operations, but can upload local media bytes to Graph API when needed.
    """

    def __init__(self, *, mcp: FacebookMCPClient, page: Page) -> None:
        self._mcp = mcp
        self._page = page

    def _private_bytes(self, url):
        from backend.db.session import SessionLocal
        from backend.security.media import private_key, check_media_owner
        with SessionLocal() as db:
            check_media_owner(db, private_key(url), self._page.user_id)
        return _read_local_media_bytes(url)

    async def post_to_facebook(self, message: str) -> dict:
        return await self._mcp.post_to_facebook(message)

    async def post_image_to_facebook(self, image_url: str, caption: str) -> dict:
        if _is_local_media_url(image_url):
            data, mime = self._private_bytes(image_url)
            return await _graph_post_photo_bytes(page=self._page, image_bytes=data, mime_type=mime, caption=caption)
        return await self._mcp.post_image_to_facebook(image_url, caption)

    async def post_carousel_to_facebook(self, image_urls: list[str], caption: str) -> dict:
        import anyio
        import requests

        if not 2 <= len(image_urls) <= 10:
            raise ValueError("A carousel requires 2 to 10 images")
        ids = []
        for url in image_urls:
            if _is_local_media_url(url):
                data, mime = self._private_bytes(url)
                photo_id = await _graph_upload_photo_unpublished(page=self._page, image_bytes=data, mime_type=mime)
            else:
                photo_id = await _graph_upload_photo_unpublished(page=self._page, image_url=url)
            ids.append(photo_id)
        def publish():
            version = settings.facebook_graph_api_version or "v23.0"
            data = {"message": caption, "access_token": decrypt_token(self._page.access_token)}
            for index, photo_id in enumerate(ids):
                data[f"attached_media[{index}]"] = json.dumps({"media_fbid": photo_id})
            response = requests.post(f"https://graph.facebook.com/{version}/{self._page.page_id}/feed", data=data, timeout=90)
            result = decode_result(response.json())
            response.raise_for_status()
            require_object_id(result)
            return result
        return await anyio.to_thread.run_sync(publish)

    async def post_photo_story_to_facebook(self, image_url: str) -> dict:
        """
        Publish a Facebook Page Story (photo story).

        Notes:
        - Stories are Page-only here (not personal profile stories).
        - If the image is local (/media-files/...), we upload bytes to Graph.
        - If it's a public URL, we let Graph fetch it to create the unpublished photo.
        """
        if _is_local_media_url(image_url):
            data, mime = self._private_bytes(image_url)
            pid = await _graph_upload_photo_unpublished(page=self._page, image_bytes=data, mime_type=mime)
            return await _graph_create_photo_story(page=self._page, photo_id=pid)

        # Best-effort: if the URL is publicly reachable, Graph can fetch it.
        pid = await _graph_upload_photo_unpublished(page=self._page, image_url=image_url)
        return await _graph_create_photo_story(page=self._page, photo_id=pid)

    async def schedule_post(self, message: str, publish_time: int) -> dict:
        return await self._mcp.schedule_post(message, publish_time)

    async def reply_to_comment(self, post_id: str, comment_id: str, message: str) -> dict:
        return await self._mcp.reply_to_comment(post_id, comment_id, message)

    async def get_page_posts(self) -> dict:
        return await self._mcp.get_page_posts()

    async def get_post_comments(self, post_id: str) -> dict:
        return await self._mcp.get_post_comments(post_id)

    async def get_post_insights(self, post_id: str) -> dict:
        return await self._mcp.get_post_insights(post_id)

    async def create_comment(self, *, object_id: str, message: str) -> dict:
        return await _graph_create_comment(page=self._page, object_id=object_id, message=message)

    def __getattr__(self, name: str):
        # Forward any other MCP tool methods (like like_post, delete_comment, etc).
        return getattr(self._mcp, name)


def build_facebook_mcp_client(page: Page) -> FacebookMCPClient:
    # Use an absolute path when spawning Python so we don't double-join when `cwd`
    # is set to the repo directory (common on Windows).
    server_path_abs = str(Path(settings.facebook_mcp_server_path).resolve())
    cwd = str(Path(server_path_abs).parent)

    cfg = FacebookMCPConfig(
        # Default to the current interpreter so MCP dependencies are available.
        python=(
            sys.executable
            if (settings.facebook_mcp_python or "").strip().lower() in {"", "python", "python3"}
            else settings.facebook_mcp_python
        ),
        server_path=server_path_abs,
        access_token=decrypt_token(page.access_token),
        page_id=page.page_id,
        cwd=cwd,
        graph_version=settings.facebook_graph_api_version,
    )
    mcp = FacebookMCPClient(cfg)
    return FacebookHybridClient(mcp=mcp, page=page)  # type: ignore[return-value]
