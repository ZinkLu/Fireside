"""适配器协议与请求 / 结果值对象。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel

from fireside_llm.models.spec import Availability, ModelSpec
from fireside_llm.purposes import Purpose
from fireside_llm.types import CallContext, Message

KeyFn = Callable[[], str | None]


@dataclass(frozen=True, kw_only=True)
class CompletionRequest:
    spec: ModelSpec
    messages: tuple[Message, ...]
    purpose: Purpose
    ctx: CallContext
    max_tokens: int
    temperature: float | None = None
    timeout_s: float = 120.0
    json_schema: dict[str, Any] | None = None
    schema_name: str | None = None
    output_model: type[BaseModel] | None = None
    native_schema: bool = False  # True → 用提供方原生结构化能力；False → 提示词里已附 schema
    attempt: int = 0
    repair: bool = False


@dataclass(frozen=True, kw_only=True)
class CompletionResult:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    model: str | None = None
    finish_reason: str | None = None


@dataclass(frozen=True, kw_only=True)
class EmbeddingResult:
    vectors: list[list[float]]
    tokens_in: int = 0


class ProviderAdapter(Protocol):
    name: str

    def complete(self, req: CompletionRequest) -> CompletionResult: ...

    def embed(self, spec: ModelSpec, texts: Sequence[str], *, timeout_s: float) -> EmbeddingResult: ...

    def ping(self) -> Availability: ...

    def list_models(self) -> list[ModelSpec]: ...

    def close(self) -> None: ...


def split_system(messages: Sequence[Message]) -> tuple[str, list[Message]]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    rest = [m for m in messages if m.role != "system"]
    return system, rest
