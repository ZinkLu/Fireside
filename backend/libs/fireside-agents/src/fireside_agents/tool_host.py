"Validate, execute and record tool calls for one agent run."

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode
from pydantic import BaseModel, ConfigDict, create_model
from pydantic import ValidationError as PydanticValidationError

from fireside_agents.loop import LoopRequest, LoopTool
from fireside_agents.model import ToolCallRecord
from fireside_agents.tools import ENOUGH, TurnDeps

logger = logging.getLogger(__name__)

# Correctable domain errors are returned to the model.
_TO_MODEL = frozenset({ErrorCode.E_VALIDATION, ErrorCode.E_NOT_FOUND})


@dataclass(frozen=True)
class ToolReply:
    "Tool response text and failure status."

    text: str
    is_error: bool


def _preview(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _args_model(tool: LoopTool) -> type[BaseModel]:
    "Infer an argument model from the callable after the injected dependencies."
    fields: dict[str, Any] = {}
    for p in list(inspect.signature(tool.func, eval_str=True).parameters.values())[1:]:
        annotation = p.annotation if p.annotation is not inspect.Parameter.empty else str
        fields[p.name] = (annotation, ... if p.default is inspect.Parameter.empty else p.default)
    return create_model(f"{tool.name}_args", __config__=ConfigDict(extra="forbid"), **fields)


def _invalid_arguments(tool_name: str, exc: PydanticValidationError) -> str:
    "Report the invalid argument so the model can correct the call."
    parts: list[str] = []
    for err in exc.errors():
        field = ".".join(str(x) for x in err["loc"]) or "?"
        kind = err["type"]
        if kind == "missing":
            parts.append(f"Missing argument {field}")
        elif kind == "extra_forbidden":
            parts.append(f"Unknown argument {field}")
        else:
            parts.append(f"Argument {field} is invalid: {err['msg']}")
    return f"Tool {tool_name} received invalid arguments: " + ", ".join(parts)


class ToolHost:
    "Own the executable catalog and observations for one request."

    def __init__(
        self, tools: Sequence[LoopTool], deps: TurnDeps, *, on_status: Callable[[str], None] | None = None
    ) -> None:
        self.deps = deps
        self.on_status = on_status
        self._tools = tuple(tools)
        self._by_name = {t.name: t for t in self._tools}
        if len(self._by_name) != len(self._tools):
            raise RuntimeError(f"Duplicate tool name: {[t.name for t in self._tools]}")
        self._validators = {t.name: _args_model(t) for t in self._tools}

    @property
    def tools(self) -> tuple[LoopTool, ...]:
        "Return the tools in a stable order."
        return self._tools

    @classmethod
    def for_request(cls, request: LoopRequest[Any]) -> ToolHost:
        "Build a tool host for this request."
        return cls(request.tools, request.deps, on_status=request.on_tool_status)

    async def call(self, name: str, arguments: Mapping[str, object]) -> ToolReply:
        "Validate the arguments, run the tool and record its outcome."
        deps = self.deps
        deps.check_cancel()
        tool = self._by_name.get(name)
        if tool is None:  # 2
            text = f"Unknown tool: {name}"
            logger.warning("tool host: unknown tool %s seat=%s", name, deps.ctx.seat_id)
            deps.tool_calls.append(ToolCallRecord(name=name, args=dict(arguments), error=text))
            return ToolReply(text, is_error=True)
        try:  # 3
            validated = self._validators[name].model_validate(dict(arguments)).model_dump()
        except PydanticValidationError as exc:
            text = _invalid_arguments(name, exc)
            logger.info("tool %s rejected bad arguments seat=%s: %s", name, deps.ctx.seat_id, text)
            deps.tool_calls.append(ToolCallRecord(name=name, args=dict(arguments), error=text))
            return ToolReply(text, is_error=True)
        if not tool.terminal and len(deps.tool_calls) >= deps.max_tool_calls:  # 4
            logger.info("tool %s skipped: per-turn limit %d reached", name, deps.max_tool_calls)
            deps.tool_calls.append(ToolCallRecord(name=name, args=validated, result_preview=ENOUGH, error="limit"))
            return ToolReply(ENOUGH, is_error=False)
        if tool.status is not None and self.on_status is not None:  # 5
            self.on_status(tool.status)
        t0 = time.monotonic()  # 6
        try:
            result = await asyncio.wait_for(tool.func(deps, **validated), timeout=deps.config.tool_timeout_s)
        except BaseException as exc:  # noqa: BLE001 - propagate fatal errors and cancellation
            ms = int((time.monotonic() - t0) * 1000)  # 7
            deps.tool_calls.append(
                ToolCallRecord(name=name, args=validated, ms=ms, error=f"{type(exc).__name__}: {exc}")
            )
            if isinstance(exc, DomainError) and exc.code in _TO_MODEL:
                logger.info("tool %s rejected seat=%s: %s", name, deps.ctx.seat_id, exc.message)
                return ToolReply(exc.message, is_error=True)
            logger.warning("tool %s aborts this run seat=%s: %s", name, deps.ctx.seat_id, exc)
            deps.fatal = exc  # 8
            raise
        ms = int((time.monotonic() - t0) * 1000)  # 7
        text = "\n".join(result) if isinstance(result, list) else result
        deps.tool_calls.append(
            ToolCallRecord(
                name=name, args=validated, ms=ms, result_preview=_preview(text, deps.config.tool_result_preview_chars)
            )
        )
        logger.debug("tool %s ok seat=%s ms=%d", name, deps.ctx.seat_id, ms)
        return ToolReply(text, is_error=False)  # 8


__all__ = ["ToolHost", "ToolReply"]
