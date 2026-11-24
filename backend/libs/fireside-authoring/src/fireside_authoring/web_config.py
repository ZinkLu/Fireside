"""Configuration for author-requested web search."""

from typing import Literal

from pydantic import BaseModel, Field


class WebSearchConfig(BaseModel):
    provider: Literal["wikipedia", "brave", "disabled"] = "wikipedia"
    language: Literal["zh", "en", "ja", "fr", "de", "es"] = "zh"
    max_results: int = Field(default=5, ge=1, le=10)
    timeout_s: float = Field(default=15, ge=1, le=60)
