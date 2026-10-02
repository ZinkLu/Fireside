"""访问配置段（YAML 键 ``access``）。``token`` 即 FIRESIDE_TOKEN。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AccessConfig(BaseModel):
    token: str | None = None
    public_base_url: str = "http://127.0.0.1:8000"
    session_days: int = Field(default=30, ge=1)
    invite_max_days: int = Field(default=7, ge=1)
    invite_default_days: int = Field(default=7, ge=1)
