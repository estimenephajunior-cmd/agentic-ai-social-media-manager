from __future__ import annotations

import os
from pathlib import Path

from config.settings import settings

from backend.media_engine.storage.base import MediaStorage


class LocalMediaStorage(MediaStorage):
    def __init__(self) -> None:
        self._root = Path(settings.media_local_dir)
        self._root.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, *, key: str, data: bytes, content_type: str) -> str:
        # key should be a relative path without traversal.
        # content_type is currently unused for local storage but kept for parity with S3/CDN storage.
        _ = content_type
        safe = key.replace("\\", "/").lstrip("/").replace("..", "_")
        path = (self._root / safe).resolve()
        # Ensure inside root
        if self._root.resolve() not in path.parents and path != self._root.resolve():
            raise RuntimeError("Invalid storage key")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        rel = safe
        return f"/media-files/{rel}"

    def put_png(self, *, key: str, png_bytes: bytes) -> str:
        return self.put_bytes(key=key, data=png_bytes, content_type="image/png")
