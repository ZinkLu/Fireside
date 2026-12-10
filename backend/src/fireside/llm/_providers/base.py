"""Provider discovery and availability contracts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel

from fireside.models.llm import Availability, CallContext, Message, ModelSpec, Purpose

KeyFn = Callable[[], str | None]


@dataclass(frozen=True, kw_only=True)
class CompletionRequest:
    spec: ModelSpec
    messages: tuple[Message, ...]
    purpose: Purpose
    ctx: CallContext
    max_tokens: int | None = None
    temperature: float | None = None
    timeout_s: float = 120.0
    json_schema: dict[str, Any] | None = None
    schema_name: str | None = None
    output_model: type[BaseModel] | None = None
    # Use native structured output when supported. Otherwise the prompt contains the schema.
    native_schema: bool = False
    attempt: int = 0
    repair: bool = False


@dataclass(frozen=True, kw_only=True)
class CompletionResult:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    model: str | None = None
    finish_reason: str | None = None


class ProviderAdapter(Protocol):
    """Probe a declared provider; endpoint responses never register selectable models."""

    name: str

    def ping(self) -> Availability: ...

    def close(self) -> None: ...
