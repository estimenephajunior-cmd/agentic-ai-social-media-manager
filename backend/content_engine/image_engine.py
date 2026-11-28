from __future__ import annotations

from dataclasses import dataclass
from config.settings import settings
from backend.media_engine.providers.openai_images import OpenAIImagesProvider


@dataclass(frozen=True)
class GeneratedImage:
    provider: str
    model: str
    prompt: str
    b64_png: str | None = None
    url: str | None = None


class ImageGenerationEngine:
    """Compatibility entry point backed by the shared image provider."""

    def generate(self, *, prompt: str, size: str = "1024x1024") -> GeneratedImage:
        if not settings.openai_api_key:
            raise RuntimeError("Image generation not configured. Set OPENAI_API_KEY.")
        provider = OpenAIImagesProvider(api_key=settings.openai_api_key, model=settings.openai_image_model)
        item = provider.generate_result(prompt=prompt, size=size)
        return GeneratedImage(provider=provider.name, model=provider.model_used, prompt=prompt,
                              b64_png=item.get("b64_json"), url=item.get("url"))
