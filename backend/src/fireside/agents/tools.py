"Define provider-independent agent tools."

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, create_model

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

    def check_cancel(self) -> None:
        if self.fatal is not None:
            raise self.fatal
        if self.ctx.cancel_check is not None:
            self.ctx.cancel_check()


# Names leave room for a transport prefix within the provider limit.
TOOL_NAME_RULE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def arguments_model(fn: Callable[..., Awaitable[str | list[str]]]) -> type[BaseModel]:
    "Build the tool's one argument model from the annotated parameters after the injected dependencies."
    fields: dict[str, Any] = {}
    for p in list(inspect.signature(fn, eval_str=True).parameters.values())[1:]:
        if p.kind not in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) or p.annotation is inspect.Parameter.empty:
            raise RuntimeError(f"Tool {fn.__name__}: parameter {p.name} must be an annotated keyword argument")
        fields[p.name] = (p.annotation, ... if p.default is inspect.Parameter.empty else p.default)
    return create_model(f"{fn.__name__}_args", __config__=ConfigDict(extra="forbid"), **fields)


def define_tool(
    fn: Callable[..., Awaitable[str | list[str]]], *, status: str | None = None, terminal: bool = False
) -> LoopTool:
    "Build a tool from its annotated function."
    if TOOL_NAME_RULE.fullmatch(fn.__name__) is None:
        raise RuntimeError(f"Invalid tool name: {fn.__name__} (expected {TOOL_NAME_RULE.pattern})")
    return LoopTool(
        name=fn.__name__,
        description=(inspect.getdoc(fn) or "").strip(),
        args=arguments_model(fn),
        func=fn,
        terminal=terminal,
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
