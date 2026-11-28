from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests
from backend.security.http import safe_get, public_destination


@dataclass(frozen=True)
class GeminiFileRef:
    uri: str
    mime_type: str


def guess_mime_type_from_url(url: str, *, default: str) -> str:
    u = (url or "").lower()
    if u.endswith(".mp4"):
        return "video/mp4"
    if u.endswith(".webm"):
        return "video/webm"
    if u.endswith(".mov"):
        return "video/quicktime"
    if u.endswith(".mkv"):
        return "video/x-matroska"
    if u.endswith(".png"):
        return "image/png"
    if u.endswith(".webp"):
        return "image/webp"
    if u.endswith(".gif"):
        return "image/gif"
    if u.endswith(".jpg") or u.endswith(".jpeg"):
        return "image/jpeg"
    return default


def download_http_bytes(
    url: str,
    *,
    max_bytes: int,
    expected_mime_prefix: str | None = None,
    timeout_s: int = 60,
) -> tuple[bytes, str]:
    p = urlparse(url)
    if p.scheme not in {"http", "https"}:
        raise RuntimeError("url must be http/https")

    resp = safe_get(url, max_bytes=max_bytes, timeout=timeout_s)
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed to fetch media: {resp.status_code}")

    mime = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if not mime:
        mime = guess_mime_type_from_url(url, default="application/octet-stream")

    if expected_mime_prefix and not mime.startswith(expected_mime_prefix):
        # Some CDNs return application/octet-stream; allow a fallback guess by URL.
        guessed = guess_mime_type_from_url(url, default=mime)
        if expected_mime_prefix and not guessed.startswith(expected_mime_prefix):
            raise RuntimeError(f"Unexpected content-type: {mime}")
        mime = guessed

    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise RuntimeError("Media too large for server-side fetch limit")
        chunks.append(chunk)
    return b"".join(chunks), mime


def upload_bytes_resumable(
    *,
    api_key: str,
    data: bytes,
    mime_type: str,
    display_name: str,
    timeout_s: int = 120,
) -> GeminiFileRef:
    """
    Upload bytes to the Gemini Files API via the resumable upload flow.

    Returns a file uri suitable to use with generateContent "file_data".
    """
    if not api_key or not api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is required")

    mt = (mime_type or "application/octet-stream").split(";", 1)[0].strip() or "application/octet-stream"
    start_url = "https://generativelanguage.googleapis.com/upload/v1beta/files"

    start_headers = {
        "x-goog-api-key": api_key,
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(len(data)),
        "X-Goog-Upload-Header-Content-Type": mt,
        "Content-Type": "application/json",
    }
    start_payload: dict[str, Any] = {"file": {"display_name": display_name}}
    start_resp = requests.post(start_url, headers=start_headers, data=json.dumps(start_payload), timeout=timeout_s)
    if start_resp.status_code >= 400:
        raise RuntimeError(f"Files API start failed: {start_resp.status_code} {start_resp.text[:2000]}")

    upload_url = start_resp.headers.get("x-goog-upload-url") or start_resp.headers.get("X-Goog-Upload-Url")
    if not upload_url:
        raise RuntimeError("Files API start missing x-goog-upload-url header")
    public_destination(upload_url, allowed_hosts={"generativelanguage.googleapis.com"})

    upload_headers = {
        "x-goog-api-key": api_key,
        "Content-Length": str(len(data)),
        "X-Goog-Upload-Offset": "0",
        "X-Goog-Upload-Command": "upload, finalize",
    }
    upload_resp = requests.post(upload_url, headers=upload_headers, data=data, timeout=timeout_s, allow_redirects=False)
    try:
        info = upload_resp.json()
    except ValueError:
        raise RuntimeError(f"Files API upload non-JSON response: {upload_resp.status_code} {upload_resp.text[:2000]}")
    if upload_resp.status_code >= 400:
        raise RuntimeError(f"Files API upload failed: {upload_resp.status_code} {info}")

    file_info = info.get("file") or {}
    uri = str(file_info.get("uri") or "").strip()
    mt2 = str(file_info.get("mimeType") or mt).strip() or mt
    if not uri:
        raise RuntimeError(f"Files API upload missing file.uri: {info}")
    return GeminiFileRef(uri=uri, mime_type=mt2)


def to_base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")

