"""Access control configuration."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr, field_validator


class AccessConfig(BaseModel):
    token: str | None = None
    # Public base URL for invitations, derived from the bind address by default.
    public_base_url: str = ""
    # Preserve whether the base URL was explicitly configured when choosing the request host.
    _base_url_explicit: bool = PrivateAttr(default=False)
    session_days: int = Field(default=30, ge=1)
    invite_max_days: int = Field(default=7, ge=1)
    invite_default_days: int = Field(default=7, ge=1)

    @field_validator("token", mode="before")
    @classmethod
    def _token_as_text(cls, value: object) -> object:
        # Numeric YAML credentials are still text credentials.
        return str(value) if isinstance(value, (int, float)) else value


class PreferencesConfig(BaseModel):
    """Default display, language and currency preferences."""

    theme: str = "system"
    currency: Literal["CNY", "USD"] = "CNY"
    fx_rate: float = 7.2
    language: str = "zh-CN"
    display_name: str = "Me"
    avatar_ref: str | None = None
