"Validate, execute and record tool calls for one agent run."

from __future__ import annotations

import json
import logging
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.redaction import Redactor
from pydantic import ValidationError as PydanticValidationError

from fireside.agents.loop import LoopRequest, LoopTool
from fireside.agents.tools import ENOUGH, TurnDeps
from fireside.models.agents import ToolCallRecord

logger = logging.getLogger(__name__)

# Cancellation and interruption end the run as control flow; they never become tool results.
_CONTROL = frozenset({ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED})
_INPUT_CHARS = 120
_CAUSES = 3


@dataclass(frozen=True)
class ToolReply:
    "Tool response text and failure status."

    text: str
    is_error: bool


def _preview(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def is_control_flow(exc: BaseException) -> bool:
    "Cancellation, interruption and process signals propagate instead of returning to the model."
    return not isinstance(exc, Exception) or (isinstance(exc, DomainError) and exc.code in _CONTROL)


def _describe(exc: BaseException) -> str:
    "The exception's type with its original code, message and details."
    kind = type(exc).__name__
    if isinstance(exc, DomainError):
        text = f"{kind} {exc.code.value}: {exc.message}"
        if exc.details:
            text += "\nDetails: " + json.dumps(exc.details, ensure_ascii=False, default=str)
        return text
    message = str(exc)
    return f"{kind}: {message}" if message else kind


def _causes(exc: BaseException) -> list[BaseException]:
    out: list[BaseException] = []
    current = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    while current is not None and len(out) < _CAUSES:
        out.append(current)
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    return out


def _failure(tool: str, exc: BaseException) -> str:
    "What the model reads about a failed call: the original error and what caused it, secrets masked."
    lines = [f"Tool {tool} failed with {_describe(exc)}"]
    lines += [f"Caused by {_describe(cause)}" for cause in _causes(exc)]
    return Redactor.redact("\n".join(lines))


def _input(value: object) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except ValueError:
        text = repr(value)
    return _preview(text, _INPUT_CHARS)


def _invalid_arguments(tool: str, exc: PydanticValidationError) -> str:
    "Each validation error as pydantic reports it: location, message, error type and the rejected input."
    count = exc.error_count()
    lines = [f"Tool {tool} failed with invalid arguments ({count} error{'s' if count != 1 else ''}):"]
    for err in exc.errors(include_url=False):
        loc = ".".join(str(x) for x in err["loc"]) or "(arguments)"
        detail = f"type={err['type']}"
        if err["type"] != "missing":
            detail += f", input={_input(err['input'])}"
        lines.append(f"- {loc}: {err['msg']} [{detail}]")
    return Redactor.redact("\n".join(lines))


class ToolHost:
    "Own the executable catalog and observations for one request."

    def __init__(
        self,
        tools: Sequence[LoopTool],
        deps: TurnDeps,
        *,
        on_status: Callable[[str], None] | None = None,
        run: str = "",
    ) -> None:
        self.deps = deps
        self.on_status = on_status
        self.run = run
        self._tools = tuple(tools)
        self._by_name = {t.name: t for t in self._tools}
        if len(self._by_name) != len(self._tools):
            raise RuntimeError(f"Duplicate tool name: {[t.name for t in self._tools]}")

    @property
    def tools(self) -> tuple[LoopTool, ...]:
        "Return the tools in a stable order."
        return self._tools

    @classmethod
    def for_request(cls, request: LoopRequest[Any]) -> ToolHost:
        "Build a tool host for this request."
        return cls(request.tools, request.deps, on_status=request.on_tool_status, run=request.name)

    def _reply(self, text: str, record: ToolCallRecord, *, is_error: bool = False) -> ToolReply:
        budget = self.deps.output_budget
        if budget is not None:
            if record.error is not None:
                # Exhaustion notices and tool errors are capped to one page,
                # never clipped to empty text and never charged against the data budget.
                text = text[: budget.page_chars]
            else:
                if len(text) > budget.page_limit:
                    # A successful read has already recorded evidence. Never silently truncate that evidence.
                    raise RuntimeError(f"Tool {record.name} exceeded its page budget")
                budget.remaining -= len(text)
        self.deps.tool_calls.append(
            record.model_copy(
                update={
                    "result_chars": len(text),
                    "result_preview": "" if is_error else _preview(text, self.deps.config.tool_result_preview_chars),
                }
            )
        )
        return ToolReply(text, is_error=is_error)

    def _log_failure(self, tool: str, call_id: str | None, exc: BaseException, ms: int) -> None:
        "Log the call's identity and the complete exception chain, secrets masked."
        ctx = self.deps.ctx
        context = {
            "tool": tool,
            "tool_call_id": call_id,
            "agent_run": self.run,
            "agent_role": self.deps.role,
            "world_id": ctx.world_id,
            "game_id": ctx.game_id,
            "seat_id": ctx.seat_id,
            "job_id": ctx.job_id,
            "agent_trace_id": ctx.trace_id,
        }
        chain = Redactor.redact("".join(traceback.format_exception(exc)).rstrip())
        logger.warning(
            "tool %s failed and was returned to the model run=%s call=%s role=%s world=%s game=%s seat=%s ms=%d\n%s",
            tool,
            self.run,
            call_id,
            self.deps.role,
            ctx.world_id,
            ctx.game_id,
            ctx.seat_id,
            ms,
            chain,
            extra=context,
        )

    async def call(self, name: str, arguments: Mapping[str, object], *, call_id: str | None = None) -> ToolReply:
        "Validate the arguments once, run the tool with typed values and record its outcome."
        deps = self.deps
        deps.check_cancel()
        if deps.output_budget and deps.output_budget.page_limit < 400:
            return self._reply(ENOUGH, ToolCallRecord(name=name, args=dict(arguments), error="limit"))
        tool = self._by_name.get(name)
        if (tool is None or not tool.terminal) and len(deps.tool_calls) >= deps.max_tool_calls:
            logger.info("tool %s skipped: per-turn limit %d reached run=%s", name, deps.max_tool_calls, self.run)
            return self._reply(ENOUGH, ToolCallRecord(name=name, args=dict(arguments), error="limit"))
        if tool is None:
            text = f"Unknown tool: {name}"
            logger.warning("tool host: unknown tool %s run=%s call=%s", name, self.run, call_id)
            return self._reply(text, ToolCallRecord(name=name, args=dict(arguments), error=text), is_error=True)
        try:
            args = tool.args.model_validate(dict(arguments))
        except PydanticValidationError as exc:
            text = _invalid_arguments(name, exc)
            logger.info("tool %s rejected its arguments run=%s call=%s: %s", name, self.run, call_id, text)
            return self._reply(text, ToolCallRecord(name=name, args=dict(arguments), error=text), is_error=True)
        values = {field: getattr(args, field) for field in type(args).model_fields}
        recorded = args.model_dump(mode="json")
        if tool.status is not None and self.on_status is not None:
            self.on_status(tool.status)
        t0 = time.monotonic()
        try:
            result = await tool.func(deps, **values)
        except BaseException as exc:
            ms = int((time.monotonic() - t0) * 1000)
            if is_control_flow(exc):
                deps.tool_calls.append(
                    ToolCallRecord(name=name, args=recorded, ms=ms, error=f"{type(exc).__name__}: {exc}")
                )
                logger.info("tool %s stopped by %s run=%s call=%s", name, type(exc).__name__, self.run, call_id)
                # The next checkpoint raises it again should anything between here and the loop absorb it.
                deps.fatal = exc
                raise
            text = _failure(name, exc)
            self._log_failure(name, call_id, exc, ms)
            return self._reply(text, ToolCallRecord(name=name, args=recorded, ms=ms, error=text), is_error=True)
        ms = int((time.monotonic() - t0) * 1000)
        text = "\n".join(result) if isinstance(result, list) else result
        logger.debug("tool %s ok run=%s call=%s ms=%d", name, self.run, call_id, ms)
        return self._reply(text, ToolCallRecord(name=name, args=recorded, ms=ms))


__all__ = ["ToolHost", "ToolReply", "is_control_flow"]
