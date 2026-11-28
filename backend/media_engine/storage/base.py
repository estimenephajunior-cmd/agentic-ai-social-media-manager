from __future__ import annotations

from abc import ABC, abstractmethod


class MediaStorage(ABC):
    @abstractmethod
    def put_bytes(self, *, key: str, data: bytes, content_type: str) -> str:
        """Store bytes and return a retrievable URL/path."""

    @abstractmethod
    def put_png(self, *, key: str, png_bytes: bytes) -> str:
        """Store PNG and return a retrievable URL/path."""
