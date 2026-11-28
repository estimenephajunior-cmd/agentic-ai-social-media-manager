from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Root settings shared by backend services (API + workers).

    Keep secrets in environment variables (or a secrets manager in production).
    """

    # Local dev ergonomics:
    # - Prefer an explicit ENV_FILE if set
    # - Otherwise, use .env when present (Docker/prod-like)
    # - Otherwise, fall back to .env.nodocker for the no-docker workflow
    _env_file = os.getenv("ENV_FILE")
    if _env_file:
        _env_files: tuple[str, ...] = (_env_file,)
    else:
        if Path(".env").exists():
            _env_files = (".env",)
        elif Path(".env.nodocker").exists():
            _env_files = (".env.nodocker",)
        else:
            _env_files = (".env",)

    model_config = SettingsConfigDict(env_file=_env_files, extra="ignore")

    # Core
    environment: str = "local"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    public_base_url: str | None = None  # e.g. https://your-domain.com (used to build public media URLs)

    # Storage
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/agentic"
    redis_url: str = "redis://localhost:6379/0"
    # No-Docker dev mode options
    celery_always_eager: bool = False  # if true, Celery runs tasks in-process (no Redis required)
    dev_background_ticks: bool = False  # if true, API runs a background orchestrator loop (no Celery beat/worker needed)
    dev_orchestrator_interval_seconds: int = 120

    # Security
    token_encryption_key: str | None = None  # Required Fernet key for page tokens.
    allow_legacy_plaintext_tokens: bool = False  # Temporary, explicit migration compatibility only.
    auth_session_hours: int = 12
    auth_cookie_secure: bool | None = None  # Auto-enabled outside local/development/test.
    rate_limit_per_minute: int = 120
    cors_allow_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    auto_migrate: bool = True
    proxy_shared_secret: str | None = None
    generation_concurrency: int = 2

    # AI Providers
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None
    ai_provider: str = "openai"  # openai|anthropic
    # Per OpenAI model selection guidance, start with gpt-5.4 for complex reasoning/coding/agentic workflows.
    # If your account doesn't have access, the OpenAIProvider will automatically fall back to smaller models.
    openai_text_model: str = "gpt-5.4"
    openai_image_model: str = "gpt-image-1"
    anthropic_text_model: str = "claude-3-5-sonnet-latest"
    gemini_text_model: str = "gemini-3-flash-preview"
    # Vision tasks also use generateContent; default to the same text model unless overridden.
    gemini_vision_model: str = "gemini-3-flash-preview"
    # Video understanding tasks also use generateContent; default to the same text model unless overridden.
    gemini_video_model: str = "gemini-3-flash-preview"

    # Gemini native image generation ("Nano Banana")
    gemini_image_model: str = "gemini-3.1-flash-image-preview"

    # Imagen (high-fidelity text-to-image) models via Gemini API
    gemini_imagen_model: str = "imagen-4.0-generate-001"
    gemini_imagen_ultra_model: str = "imagen-4.0-ultra-generate-001"
    gemini_imagen_fast_model: str = "imagen-4.0-fast-generate-001"

    # Veo video generation (Gemini API long-running operations)
    gemini_veo_model: str = "veo-3.1-generate-preview"
    gemini_veo_fast_model: str = "veo-3.1-fast-generate-preview"

    # Optional comma-separated fallbacks (tried in order) if the selected model is unavailable.
    # Example: "gpt-5.4,gpt-5.1,gpt-5-mini,gpt-4.1-mini"
    openai_text_model_fallbacks: str = "gpt-5.4,gpt-5.1,gpt-5-mini,gpt-4.1-mini"
    # Example: "gpt-image-1,gpt-image-1-mini,dall-e-3"
    openai_image_model_fallbacks: str = "gpt-image-1,gpt-image-1-mini,dall-e-3"

    # Media storage (Module 4)
    media_storage: str = "local"  # local|s3
    media_local_dir: str = "media"

    # S3-compatible settings (optional; required if media_storage=s3)
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    s3_bucket: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    # Optional: a public base URL for objects (e.g. CloudFront). If not set, we use the S3 URL when possible.
    s3_public_base_url: str | None = None

    # Stable Diffusion (optional; Automatic1111 API)
    stable_diffusion_api_url: str | None = None  # e.g. http://localhost:7860

    # StabilityAI Platform REST v2beta (optional)
    stability_api_key: str | None = None
    stability_default_service: str = "core"  # core|ultra|sd3
    stability_output_format: str = "png"  # png|jpeg|webp
    stability_sd3_model: str = "sd3.5-large"
    stability_sd3_mode: str = "text-to-image"  # text-to-image|image-to-image
    stability_client_id: str | None = None
    stability_client_user_id: str | None = None
    stability_client_version: str | None = None

    # Module 9: Multi-agent orchestrator
    orchestrator_enabled: bool = True

    # Facebook MCP integration (Module 1)
    # Defaults assume the repo is checked out alongside this project root.
    facebook_mcp_server_path: str = "facebook-mcp-server/server.py"
    facebook_mcp_python: str = "python"
    facebook_graph_api_version: str = "v23.0"


settings = Settings()
