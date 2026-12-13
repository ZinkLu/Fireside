"""Media upload and integrity settings."""

from __future__ import annotations

from pydantic import BaseModel, Field


class MediaConfig(BaseModel):
    max_upload_mb: float = Field(default=50, gt=0)
    integrity_sample: int = Field(default=20, ge=0)

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)
