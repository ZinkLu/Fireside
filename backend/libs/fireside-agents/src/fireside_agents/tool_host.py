"""工具宿主（22-tool-layer.md §3.2）：一次 loop 调用的唯一工具执行入口，调用结束即弃（INV-2）。

参数校验、每回合上限、取消、调用记录、结果文本与失败分类只在这里实现一次（D-069）；工具函数只做业务。
两种传输——MCP 工具桥（``loops._mcp_bridge``）与 pydantic-ai 直连（``loops.pydantic_ai.bind_tools``）——
都只把调用转给 ``ToolHost.call``，同一组调用产出相同的模型可见文本与相同的调用记录。

失败语义（§3.5，顺序即契约）：

- 未知工具、参数不合规：错误文字（说明哪里不对）交回模型，回合继续，记录带原因；
- 工具抛 ``E_VALIDATION`` / ``E_NOT_FOUND``：异常的 message 交回模型，回合继续，记录带原因；
- 达到每回合上限：返回 ``ENOUGH``（不算错误），记录 ``error="limit"``；
- 取消（``E_CANCELLED`` / ``E_INTERRUPTED`` / ``CancelledError``）与其余一切（``ProviderError``、
  ``E_BUDGET_EXCEEDED``、单次超时、未预期异常）：中止本次 run——写调用记录、把原异常记进
  ``deps.fatal`` 并原样上抛；MCP 传输回一条「本回合已中止」的 isError，loop 在下一个
  ``check_cancel`` 检查点抛出原异常。
"""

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

#: host.call 需要中止时 MCP 传输交回模型的文字（原异常经 deps.fatal 在下一个检查点上抛）。
ABORTED = "本回合已中止。"

#: 交回模型的白名单（模型能改正的错）；其余一律中止，不靠猜测分类。
_TO_MODEL = frozenset({ErrorCode.E_VALIDATION, ErrorCode.E_NOT_FOUND})


@dataclass(frozen=True)
class ToolReply:
    """一次工具调用的宿主侧结果：模型可见文本与是否出错。"""

    text: str
    is_error: bool


def _preview(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _args_model(tool: LoopTool) -> type[BaseModel]:
    """按工具函数签名（跳过首参 deps）生成参数校验模型：缺省值保留，多出的字段拒绝。"""
    fields: dict[str, Any] = {}
    for p in list(inspect.signature(tool.func, eval_str=True).parameters.values())[1:]:
        annotation = p.annotation if p.annotation is not inspect.Parameter.empty else str
        fields[p.name] = (annotation, ... if p.default is inspect.Parameter.empty else p.default)
    return create_model(f"{tool.name}_args", __config__=ConfigDict(extra="forbid"), **fields)


def _invalid_arguments(tool_name: str, exc: PydanticValidationError) -> str:
    """参数校验失败 → 给模型的中文说明：哪个字段、哪里不对。"""
    parts: list[str] = []
    for err in exc.errors():
        field = ".".join(str(x) for x in err["loc"]) or "?"
        kind = err["type"]
        if kind == "missing":
            parts.append(f"缺少参数 {field}")
        elif kind == "extra_forbidden":
            parts.append(f"不认识的参数 {field}")
        else:
            parts.append(f"参数 {field} 不对：{err['msg']}")
    return f"调用 {tool_name} 的参数不合规：" + "；".join(parts)


class ToolHost:
    """一次 loop 调用的工具宿主：唯一执行入口，调用结束即弃。"""

    def __init__(
        self, tools: Sequence[LoopTool], deps: TurnDeps, *, on_status: Callable[[str], None] | None = None
    ) -> None:
        self.deps = deps
        self.on_status = on_status
        self._tools = tuple(tools)
        self._by_name = {t.name: t for t in self._tools}
        if len(self._by_name) != len(self._tools):  # 目录各自做过命名自检；混用两套目录才会撞上
            raise RuntimeError(f"本次工具目录里有重名的工具：{[t.name for t in self._tools]}")
        self._validators = {t.name: _args_model(t) for t in self._tools}
        #: 有客户端拉过工具列表（直连传输在绑定时置位）。
        self.listed = asyncio.Event()

    @property
    def tools(self) -> tuple[LoopTool, ...]:
        """本次目录，顺序稳定。"""
        return self._tools

    @classmethod
    def for_request(cls, request: LoopRequest[Any]) -> ToolHost:
        """loop 在 ``run`` 里打开本次调用宿主的共用入口。"""
        return cls(request.tools, request.deps, on_status=request.on_tool_status)

    async def call(self, name: str, arguments: Mapping[str, object]) -> ToolReply:
        """执行一次工具调用（步骤顺序即契约，见模块 docstring）。"""
        deps = self.deps
        deps.check_cancel()  # 1（fatal 非空时在这里原样抛出；这一步自身抛出的不记调用记录）
        tool = self._by_name.get(name)
        if tool is None:  # 2
            text = f"没有这个工具：{name}"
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
        if len(deps.tool_calls) >= deps.profile.max_tool_calls:  # 4
            logger.info("tool %s skipped: per-turn limit %d reached", name, deps.profile.max_tool_calls)
            deps.tool_calls.append(ToolCallRecord(name=name, args=validated, result_preview=ENOUGH, error="limit"))
            return ToolReply(ENOUGH, is_error=False)
        if tool.status is not None and self.on_status is not None:  # 5
            self.on_status(tool.status)
        t0 = time.monotonic()  # 6
        try:
            result = await asyncio.wait_for(tool.func(deps, **validated), timeout=deps.config.tool_timeout_s)
        except BaseException as exc:  # noqa: BLE001 - §3.5：白名单交回模型，取消与其余一切记 fatal 并原样上抛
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


__all__ = ["ABORTED", "ToolHost", "ToolReply"]
