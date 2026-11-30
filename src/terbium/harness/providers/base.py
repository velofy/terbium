"""Provider interface. Concrete providers lazy-import their SDK so the base
library never hard-depends on any AI package."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional


def sniff_image_mime(data: bytes) -> str:
    """Detect image MIME type from magic bytes, defaulting to image/png."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


class LLMProvider(ABC):
    @abstractmethod
    def complete(self, prompt: str, system: str, tier: str, image_png: Optional[bytes] = None) -> str:
        """Return the model's text response. May include a rendered page image."""
        ...
