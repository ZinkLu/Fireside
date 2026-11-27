"""Media upload, integrity and image dimensions settings."""

from __future__ import annotations

from pydantic import BaseModel, Field


class MediaConfig(BaseModel):
    max_upload_mb: float = Field(default=50, gt=0)
    thumb_px: int = Field(default=256, ge=16)
    medium_px: int = Field(default=1024, ge=64)
    integrity_sample: int = Field(default=20, ge=0)

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)

    def variant_px(self) -> dict[str, int]:
        return {"thumb": self.thumb_px, "medium": self.medium_px}
