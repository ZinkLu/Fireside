"Define provider-independent agent tools."

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import NoneType, UnionType
from typing import Annotated, Any, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, GetCoreSchemaHandler, create_model
from pydantic_core import CoreSchema, core_schema

from fireside.agents.config import AgentsConfig
from fireside.agents.loop import LoopTool
from fireside.models.agents import ToolCallRecord
from fireside.models.llm import CallContext

logger = logging.getLogger(__name__)

ENOUGH = "The tool budget is exhausted. Finish this response."


@dataclass
class ToolOutputBudget:
    """Character limits shared by page builders and the tool host for one request."""

    page_chars: int
    remaining: int

    @property
    def page_limit(self) -> int:
        # Keep enough room for the first exhaustion notice after the last data page.
        return min(self.page_chars, self.remaining - len(ENOUGH))


@dataclass
class TurnDeps:
    "Dependencies and observations scoped to one turn."

    role: str
    ctx: CallContext
    config: AgentsConfig
    max_tool_calls: int = 4
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    output_budget: ToolOutputBudget | None = None
    # The next checkpoint re-raises the failure recorded by the tool host.
    fatal: BaseException | None = None
    private_records: Callable[[], Awaitable[str]] | None = None
    completion_check: Callable[[], Awaitable[str | None]] | None = None
    # What a summary of this conversation keeps, whether the run's history overflows the context window or a stored
    # session is compacted in the background; empty for the loop's generic default. The private records follow it.
    compaction_focus: str = ""

    def check_cancel(self) -> None:
        if self.fatal is not None:
            raise self.fatal
        if self.ctx.cancel_check is not None:
            self.ctx.cancel_check()


# Names leave room for a transport prefix within the provider limit.
TOOL_NAME_RULE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


@dataclass(frozen=True)
class _OneOf:
    """Validate a string as one of these values, which its JSON Schema lists in this order as the enum.

    It stands in for a Literal built at runtime: typing caches unions and annotations by equality, and Literals are
    equal whatever their order, so one catalogue could be handed another's union with the same values in a different
    order. This marker compares its values in order.
    """

    values: tuple[str, ...]

    def __get_pydantic_core_schema__(self, source: object, handler: GetCoreSchemaHandler) -> CoreSchema:
        return core_schema.literal_schema(list(self.values))


def _one_of(tool: str, name: str, annotation: object, values: tuple[str, ...]) -> object:
    """A string parameter's annotation narrowed to fixed values; it stays optional if it was, with its metadata."""
    metadata: tuple[object, ...] = ()
    if get_origin(annotation) is Annotated:
        annotation, *rest = get_args(annotation)
        metadata = tuple(rest)
    optional = get_origin(annotation) in (Union, UnionType) and set(get_args(annotation)) == {str, NoneType}
    if annotation is not str and not optional:
        raise RuntimeError(f"Tool {tool}: parameter {name} takes fixed values, so it must be a str or str | None")
    choice = Annotated[str, _OneOf(values)]
    narrowed = choice | None if optional else choice
    return Annotated[narrowed, *metadata] if metadata else narrowed


def arguments_model(
    fn: Callable[..., Awaitable[str | list[str]]], choices: Mapping[str, Sequence[str]] | None = None
) -> type[BaseModel]:
    """Build the tool's one argument model from the annotated parameters after the injected dependencies.

    `choices` fixes the values of string parameters for one catalogue: the model advertises them, in order, as the
    parameter's enum and refuses any other value. A parameter given no values stays an open string.
    """
    params = list(inspect.signature(fn, eval_str=True).parameters.values())[1:]
    fixed = {name: tuple(dict.fromkeys(values)) for name, values in (choices or {}).items()}
    if unknown := sorted(fixed.keys() - {p.name for p in params}):
        raise RuntimeError(f"Tool {fn.__name__} has no parameter {', '.join(unknown)} to fix the values of")
    fields: dict[str, Any] = {}
    for p in params:
        if p.kind not in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) or p.annotation is inspect.Parameter.empty:
            raise RuntimeError(f"Tool {fn.__name__}: parameter {p.name} must be an annotated keyword argument")
        annotation = p.annotation
        if values := fixed.get(p.name):
            annotation = _one_of(fn.__name__, p.name, annotation, values)
        fields[p.name] = (annotation, ... if p.default is inspect.Parameter.empty else p.default)
    return create_model(f"{fn.__name__}_args", __config__=ConfigDict(extra="forbid"), **fields)


def define_tool(
    fn: Callable[..., Awaitable[str | list[str]]],
    *,
    status: str | None = None,
    choices: Mapping[str, Sequence[str]] | None = None,
) -> LoopTool:
    "Build a tool from its annotated function, with the values `choices` fixes for its string parameters."
    if TOOL_NAME_RULE.fullmatch(fn.__name__) is None:
        raise RuntimeError(f"Invalid tool name: {fn.__name__} (expected {TOOL_NAME_RULE.pattern})")
    return LoopTool(
        name=fn.__name__,
        description=(inspect.getdoc(fn) or "").strip(),
        args=arguments_model(fn, choices),
        func=fn,
        status=status,
    )


def check_tool_names(names: Iterable[str]) -> tuple[str, ...]:
    "Require valid, unique names across the catalog."
    out = tuple(names)
    bad = [n for n in out if TOOL_NAME_RULE.fullmatch(n) is None]
    clash = sorted({n for n in out if out.count(n) > 1})
    if bad or clash:
        raise RuntimeError(
            f"Invalid or duplicate tool names. Invalid: {bad}, duplicates: {clash} (pattern {TOOL_NAME_RULE.pattern})"
        )
    return out


__all__ = ["ENOUGH", "TOOL_NAME_RULE", "TurnDeps", "arguments_model", "check_tool_names", "define_tool"]
