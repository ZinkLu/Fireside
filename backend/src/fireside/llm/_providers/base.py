"""Provider discovery and availability contracts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from fireside.models.llm import Availability, CallContext, Message, ModelSpec, Purpose

KeyFn = Callable[[], str | None]


@dataclass(frozen=True, kw_only=True)
class CompletionRequest:
    spec: ModelSpec
    messages: tuple[Message, ...]
    purpose: Purpose
    ctx: CallContext
    schema_name: str | None = None
    output_model: type[BaseModel] | None = None
    repair: bool = False


@dataclass(frozen=True, kw_only=True)
class CompletionResult:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0


class ProviderAdapter(Protocol):
    """Probe a declared provider; endpoint responses never register selectable models."""

    name: str

    def ping(self) -> Availability: ...

    def close(self) -> None: ...
