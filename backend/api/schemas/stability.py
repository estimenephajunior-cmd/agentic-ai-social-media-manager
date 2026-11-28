from __future__ import annotations

from pydantic import BaseModel, Field


class StabilityImageInput(BaseModel):
    """
    Provide exactly one of:
    - image_url (http/https)
    - image_b64 (base64 bytes, no data: prefix)
    """

    image_url: str | None = Field(default=None, description="Public URL to an image (http/https)")
    image_b64: str | None = Field(default=None, description="Base64 image bytes (no data: prefix)")
    mime_type: str | None = Field(default=None, description="Optional MIME type override, e.g. image/png")


class RemoveBackgroundRequest(BaseModel):
    agent_id: int | None = Field(default=None, description="Optional agent id to associate the stored asset")
    input: StabilityImageInput
    output_format: str = Field(default="png", description='png or webp (Stability remove-background)')
    return_b64: bool = False


class RemoveBackgroundResponse(BaseModel):
    asset_id: int | None = None
    url: str
    content_type: str
    bytes_len: int
    b64_image: str | None = None


class ReplaceBgRelightStartRequest(BaseModel):
    subject_image: StabilityImageInput
    background_prompt: str | None = None
    background_reference: StabilityImageInput | None = None

    light_reference: StabilityImageInput | None = None
    light_source_direction: str | None = None
    light_source_strength: float | None = None

    foreground_prompt: str | None = None
    negative_prompt: str | None = None
    preserve_original_subject: bool | None = None
    original_background_depth: float | None = None
    keep_original_background: bool | None = None
    seed: int | None = None
    output_format: str = Field(default="png", description="png or webp")


class ReplaceBgRelightStartResponse(BaseModel):
    job_id: str


class AsyncResultStatusResponse(BaseModel):
    job_id: str
    status: str  # running|succeeded
    endpoint_used: str | None = None


class ReplaceBgRelightDownloadAndStoreRequest(BaseModel):
    job_id: str
    agent_id: int | None = Field(default=None, description="Optional agent id to associate the stored asset")
    output_format: str = Field(default="png", description="png or webp")
    return_b64: bool = False


class ReplaceBgRelightDownloadAndStoreResponse(BaseModel):
    asset_id: int | None = None
    url: str
    content_type: str
    bytes_len: int
    b64_image: str | None = None

