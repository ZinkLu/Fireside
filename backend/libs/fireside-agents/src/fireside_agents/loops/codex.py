"""Codex harness（``loop = "codex"``，可选依赖 ``fireside-agents[codex]``）。

经 Codex SDK 随包运行时（app-server）跑回合：一次 ``run`` = 一个新的 ephemeral thread 上的初始 turn
与至多一次修复 turn（回合结束即弃，INV-2；app-server 子进程随客户端上下文启停）。

- **工具**：Codex 的运行时面向编码代理（shell / 文件 / MCP），没有进程内 Python 工具这一层，
  所以这个 harness **不带角色工具**——请求里有工具时记一条警告后照常干演（IMM：工具侧的上限、
  取消与记录都在中立工具里，缺的只是绑定层）。导演 / 旁白 / 总结这类本就无工具的角色不受影响；
  演员会少掉回想与独白，选它演出时要知道这一点（设置页的说明文案有讲）。
- **指令**：``base_instructions`` = 最终系统指令；``sandbox=read_only``（只读沙箱，反正也没有工具）。
- **结构化输出**：``output_schema``（JSON Schema）交给 Codex 校验；``final_response`` 按对象解析，
  不合规走**一次**修复 turn（同会话续一段反馈），再失败则 ``E_MODEL_OUTPUT_INVALID``。
- **计量**：不走 ``Gateway.metered``，但同一条归因规则：一次 run = 账本一条（``_shared.record_usage``），
  密钥从 ``SecretsStore`` 取 ``openai``。Codex 不报价格，费用记为未知（``cost_unknown``）。
- **取消**：检查点在开始与每条通知；取消时中断 turn 并原样上抛。
- **转录**：通知与最终条目 dump 成 JSON；``agents.keep_thinking`` 控制剔除 reasoning 项。
- 模型只认 ``openai:<名字>`` 或裸名（``model_for``），别的提供方前缀直接拒绝。

本文件是包里唯一 import ``openai_codex`` 的地方，且全部延迟到调用时。
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_llm import Usage
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult
from fireside_agents.loops._shared import (
    Stopwatch,
    check_guards,
    dump_message,
    model_for,
    output_invalid,
    record_usage,
    transcript_json,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fireside_llm import Gateway

logger = logging.getLogger(__name__)

_INPUT_KEYS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens")
_OUTPUT_KEYS = ("output_tokens", "reasoning_output_tokens")


def _codex_sdk() -> Any:
    import openai_codex

    return openai_codex


def _usage_of(total: Any) -> Usage | None:
    if total is None:
        return None

    def take(key: str) -> int:
        value = total.get(key, 0) if isinstance(total, dict) else getattr(total, key, 0)
        return int(value or 0)

    return Usage(
        tokens_in=sum(take(k) for k in _INPUT_KEYS),
        tokens_out=sum(take(k) for k in _OUTPUT_KEYS),
        cost_unknown=True,
    )


def _usage_reported(usage: Any) -> Usage | None:
    if usage is None:
        return None
    total = usage.get("total") if isinstance(usage, dict) else getattr(usage, "total", None)
    return _usage_of(total)


def _value(value: object) -> str:
    return str(getattr(value, "value", value))


def _final_response(items: list[Any]) -> str | None:
    """从已完成条目里取最后一条最终回复；规则与 SDK 的公开 ``TurnResult`` 一致。"""
    fallback: str | None = None
    for item in reversed(items):
        root = getattr(item, "root", item)
        if _value(getattr(root, "type", "")) != "agentMessage":
            continue
        text = getattr(root, "text", None)
        if not isinstance(text, str):
            continue
        phase = getattr(root, "phase", None)
        if _value(phase) in {"final_answer", "finalAnswer"}:
            return text
        if phase is None and fallback is None:
            fallback = text
    return fallback


@dataclass(frozen=True)
class _CodexTurn:
    """消费一次公开通知流后，本 harness 真正需要的 ``TurnResult`` 字段。"""

    status: Any
    error: Any
    duration_ms: int | None
    final_response: str | None
    items: list[Any]
    usage: Any


@dataclass
class _CodexObservation:
    """一次通知流里已经观察到的终态、条目和累计用量。"""

    completed: Any = None
    items: list[Any] = field(default_factory=list)
    usage: Any = None


def _observe_notification(notif: Any, observation: _CodexObservation, capture: LoopCapture, dumped: list[Any]) -> None:
    raw = notif.payload
    payload = dump_message(raw)
    method = getattr(notif, "method", None)
    dumped.append({"method": method, "payload": payload})
    reported = getattr(raw, "token_usage", None)
    if reported is None and isinstance(payload, dict):
        reported = payload.get("token_usage")
    if reported is not None:
        observation.usage = reported
        if (observed := _usage_reported(reported)) is not None:
            capture.usage = observed
    if method == "item/completed" and (item := getattr(raw, "item", None)) is not None:
        observation.items.append(item)
    if method == "turn/completed":
        observation.completed = getattr(raw, "turn", None)


def _default_client(env: dict[str, str]) -> Any:
    """默认客户端：每回合一个 ``AsyncCodex``（app-server 随上下文启停）。"""
    sdk = _codex_sdk()
    return sdk.AsyncCodex(config=sdk.CodexConfig(env=env or None))


class CodexLoop:
    """``loops`` 注册表里的 ``codex`` 实现；``client_factory`` 供测试注入假客户端。"""

    name = "codex"

    def __init__(self, gateway: Gateway, *, config: AgentsConfig | None = None, client_factory: Any = None) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()
        self._client_factory = client_factory or _default_client

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        check_guards(request.purpose)
        model = model_for(request.ctx.model_override, "openai", "Codex")
        if request.tools:
            logger.warning(
                "codex loop has no tool binding; dropping %d tool(s) for %s", len(request.tools), request.name
            )
        schema = request.output_type.model_json_schema()
        env: dict[str, str] = {}
        if key := self.gateway.secrets.get("openai"):
            env["OPENAI_API_KEY"] = key

        watch = Stopwatch()
        dumped: list[Any] = []
        outcome = "failed"
        output: OutT | None = None
        repaired = False
        result: _CodexTurn | None = None
        try:
            async with self._client_factory(env) as client:
                request.deps.check_cancel()
                thread = await client.thread_start(
                    base_instructions=request.instructions,
                    model=model,
                    sandbox=_codex_sdk().Sandbox.read_only,
                    approval_mode=_codex_sdk().ApprovalMode.deny_all,
                    ephemeral=True,
                )
                result = await self._turn(thread, request, schema, capture, dumped)
                self._check_result(result, request.purpose)
                try:
                    output = self._parse(result, request.output_type)
                except (ValueError, PydanticValidationError) as exc:
                    repaired = True
                    logger.info("codex repairing output for %s", request.name)
                    result = await self._turn(
                        thread,
                        request,
                        schema,
                        capture,
                        dumped,
                        prompt=f"刚才的输出不合规：{exc}\n请只输出符合要求的 JSON 对象，不要包裹代码块。",
                    )
                    self._check_result(result, request.purpose)
                    try:
                        output = self._parse(result, request.output_type)
                    except (ValueError, PydanticValidationError) as exc2:
                        raise output_invalid("codex", model or "", request.purpose, [str(exc), str(exc2)]) from exc2
                outcome = "repaired" if repaired else "ok"
        finally:
            if (exc := sys.exc_info()[1]) is not None:
                outcome = (
                    "cancelled"
                    if isinstance(exc, DomainError) and exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED)
                    else "failed"
                )
            observed_usage = capture.usage
            if observed_usage is not None:
                capture.usage = replace(
                    observed_usage,
                    model=model or "codex",
                    latency_ms=watch.ms(result.duration_ms if result is not None else None),
                )
            capture.messages_json = (
                transcript_json(dumped, keep_thinking=self.config.keep_thinking) if self.config.keep_messages else None
            )
            await record_usage(
                self.gateway,
                purpose=request.purpose,
                ctx=request.ctx,
                provider="codex",
                model=model or "codex",
                outcome=outcome,
                usage=capture.usage,
            )
        if output is None:  # pragma: no cover - 成功路径必有输出；失败路径上面已经抛出
            raise RuntimeError(f"loop {self.name} finished without output")
        return LoopResult(
            output=output, requests=capture.requests, usage=capture.usage, messages_json=capture.messages_json
        )

    # ------------------------------------------------------------ 回合
    async def _turn(
        self,
        thread: Any,
        request: LoopRequest[Any],
        schema: dict[str, Any],
        capture: LoopCapture,
        dumped: list[Any],
        *,
        prompt: str | None = None,
    ) -> _CodexTurn:
        """跑一个 turn：单次消费公开通知流，同时做取消、转录、用量与结果收集。"""
        request.deps.check_cancel()
        handle = await thread.turn(prompt if prompt is not None else request.prompt, output_schema=schema)
        capture.requests += 1
        stream: AsyncIterator[Any] = handle.stream()
        observation = _CodexObservation()
        try:
            async for notif in stream:
                request.deps.check_cancel()
                _observe_notification(notif, observation, capture, dumped)
        except BaseException:
            interrupt = getattr(handle, "interrupt", None)
            if interrupt is not None:
                try:
                    await interrupt()
                except Exception:  # noqa: BLE001 - 中断失败不掩盖原始异常
                    logger.warning("codex interrupt failed", exc_info=True)
            raise
        completed = observation.completed
        if completed is None:
            raise RuntimeError("codex turn completed event not received")
        items = observation.items
        if not items:
            items = list(getattr(completed, "items", ()) or ())
        return _CodexTurn(
            status=getattr(completed, "status", "failed"),
            error=getattr(completed, "error", None),
            duration_ms=getattr(completed, "duration_ms", None),
            final_response=_final_response(items),
            items=items,
            usage=observation.usage,
        )

    def _check_result(self, result: _CodexTurn, purpose: str) -> None:
        status = _value(result.status)
        if status == "completed":
            return
        message = getattr(getattr(result, "error", None), "message", None) or f"回合状态：{status}"
        if status == "interrupted":
            raise DomainError(ErrorCode.E_INTERRUPTED, message)
        raise ProviderError(ErrorCode.E_MODEL_OUTPUT_INVALID, message, provider="codex", purpose=purpose)

    def _parse[OutT: BaseModel](self, result: _CodexTurn, output_type: type[OutT]) -> OutT:
        text = getattr(result, "final_response", None)
        if isinstance(text, str) and text.strip():
            return output_type.model_validate(json.loads(text))
        raise ValueError("回合没有给出最终回复")


__all__ = ["CodexLoop"]
