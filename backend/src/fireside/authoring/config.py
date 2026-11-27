"""Authoring request and context budgets, and author-requested web search."""

from typing import Literal

from pydantic import BaseModel, Field


class WebSearchConfig(BaseModel):
    provider: Literal["wikipedia", "brave", "disabled"] = "wikipedia"
    language: Literal["zh", "en", "ja", "fr", "de", "es"] = "zh"
    max_results: int = Field(default=5, ge=1, le=10)
    timeout_s: float = Field(default=15, ge=1, le=60)


class AuthoringConfig(BaseModel):
    context_strategy: Literal["static", "progressive"] = "progressive"
    apply_strategy: Literal["strict", "merge"] = "strict"
    tool_page_chars: int = Field(default=6000, ge=500, le=6000)
    tool_output_chars: int = Field(default=180000, ge=1000, le=180000)
    max_context_chars: int = Field(
        default=60000,
        ge=4000,
        le=200000,
        description="Static fallback context budget only; progressive strategy is not bounded by max_context_chars.",
    )
    max_history_messages: int = Field(default=20, ge=2, le=100)
    max_output_tokens: int = Field(default=6000, ge=512, le=24000)
    timeout_s: float = Field(default=120, ge=10, le=300)
    progressive_edit_timeout_s: float = Field(default=240, ge=10, le=300)
    web_search: WebSearchConfig = Field(default_factory=WebSearchConfig)
