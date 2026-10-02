"""media 配置段（YAML 键 ``media:``）。所有字段有缺省值。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class MediaConfig(BaseModel):
    max_upload_mb: float = Field(default=50, gt=0)
    max_active_generations: int = Field(default=2, ge=1)
    generation_enabled: bool = True
    max_count: int = Field(default=8, ge=1)  # 单次生成最多张数（网关还会按模型 max_count 截断）
    thumb_px: int = Field(default=256, ge=16)
    medium_px: int = Field(default=1024, ge=64)
    progress_interval_s: float = Field(default=1.0, ge=0)  # 生成进度事件节流
    integrity_sample: int = Field(default=20, ge=0)
    polish_max_tokens: int = Field(default=400, ge=32)

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)

    def variant_px(self) -> dict[str, int]:
        return {"thumb": self.thumb_px, "medium": self.medium_px}


__all__ = ["MediaConfig"]
