"""外部 harness 的共用件（``claude_sdk`` / ``codex`` / ``kimi_code`` / ``opencode``）：计量入账、模型名映射、
守卫、转录序列化、本机命令行查找与登录探测。

这些实现不走 ``Gateway.metered``（模型流量在各自 SDK 的客户端里），但归因规则不变（INV-9）：
一次 loop = 账本一条，用量经 ``LoopResult`` / ``LoopCapture`` 报回。
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_llm._pai import ensure_outside_write_transaction
from fireside_llm.purposes import Purpose, as_purpose
from fireside_llm.testing import TestProviderControl
from fireside_llm.types import Outcome, UsageRecord

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from fireside_llm import CallContext, Gateway, Usage

logger = logging.getLogger(__name__)


def check_guards(purpose: str) -> None:
    """与内置 harness 同一道门：写事务里不得跑 loop；零调用测试模式下不得发真请求。"""
    ensure_outside_write_transaction(purpose)
    TestProviderControl.check_allowed()


def model_for(model_override: str | None, provider: str, loop_title: str) -> str | None:
    """``provider:model`` 的覆盖 id → SDK 要的裸模型名；前缀不是本提供方 → 拒绝（别静默换脑）。"""
    if model_override is None or not model_override.strip():
        return None
    name = model_override.strip()
    if ":" in name:
        prefix, _, rest = name.partition(":")
        if prefix != provider or not rest:
            raise ValidationError(
                f"{loop_title} 只认 {provider} 的 id，请换运行引擎或改用它支持的提供方",
                {"model": model_override, "provider": provider, "loop": loop_title},
            )
        return rest
    return name


async def record_usage(
    gateway: Gateway,
    *,
    purpose: str | None,
    ctx: CallContext,
    provider: str,
    model: str,
    outcome: Outcome,
    usage: Usage | None,
) -> None:
    """一次 SDK loop 的账本一条（归因字段与 ``Metering.finish`` 同一套）。写失败只记日志。"""
    from fireside_kernel.context import trace_id as trace_id_var
    from fireside_kernel.ids import new_usage_id

    p: Purpose | str = as_purpose(purpose) if purpose else "model"
    tokens_in = usage.tokens_in if usage else 0
    tokens_out = usage.tokens_out if usage else 0
    rec = UsageRecord(
        id=new_usage_id(),
        ts=gateway.clock.now(),
        purpose=p,
        provider=provider,
        model=model,
        outcome=outcome,
        modality="text",
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        units=tokens_in + tokens_out,
        unit_kind="tokens",
        cost_usd_micros=usage.cost_usd_micros if usage else 0,
        cost_unknown=usage.cost_unknown if usage else True,
        latency_ms=usage.latency_ms if usage else 0,
        world_id=ctx.world_id,
        channel_id=ctx.channel_id,
        branch_id=ctx.branch_id,
        act_id=ctx.act_id,
        run_id=ctx.run_id,
        seat_id=ctx.seat_id,
        job_id=ctx.job_id,
        trace_id=ctx.trace_id or trace_id_var.get(),
    )
    await gateway.ledger.safe_record(rec)


def output_invalid(provider: str, model: str, purpose: str, errors: list[str]) -> ProviderError:
    """结构化输出两次（初次 + 一次修复）都不合规时用的错（与内置 harness 的语义一致）。"""
    return ProviderError(
        ErrorCode.E_MODEL_OUTPUT_INVALID,
        "返回的内容不符合要求的结构",
        provider=provider,
        model=model,
        purpose=purpose,
        errors=errors[-10:],
    )


def dump_message(msg: object) -> Any:
    """SDK 消息 → 可 JSON 序列化的结构（dataclass 用 asdict，pydantic 用 model_dump，其余原样）。"""
    if dataclasses.is_dataclass(msg) and not isinstance(msg, type):
        return dataclasses.asdict(msg)
    dump = getattr(msg, "model_dump", None)
    if callable(dump):
        return dump()
    return msg


def transcript_json(dumped: list[Any], *, keep_thinking: bool) -> str | None:
    """转录序列化（格式归 harness 所有，trace 只存不解析）；thinking/reasoning 块按配置剔除。"""
    if not dumped:
        return None
    kept = dumped if keep_thinking else [_strip_thinking(d) for d in dumped if not _is_thinking(d)]
    try:
        return json.dumps(kept, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001 - 序列化失败不影响调用
        logger.warning("could not serialize agent messages for trace", exc_info=True)
        return None


#: 各家转录里"思考片段"的识别：Codex 的项带 ``type: reasoning``，ACP harness 的条目带 ``type: thinking``；
#: Claude 的块 ``asdict`` 后没有 type 判别键，ThinkingBlock 的形状是 ``thinking`` + ``signature``。
_THINKING_KINDS = frozenset({"thinking", "reasoning"})


def _strip_thinking(obj: Any) -> Any:
    """递归剔除思考片段块（只动 dict 列表，别的结构原样保留）。"""
    if isinstance(obj, list):
        return [_strip_thinking(o) for o in obj if not _is_thinking(o)]
    if isinstance(obj, dict):
        return {k: _strip_thinking(v) for k, v in obj.items()}
    return obj


def _is_thinking(obj: object) -> bool:
    if not isinstance(obj, dict):
        return False
    if str(obj.get("type", "")) in _THINKING_KINDS:
        return True
    return "thinking" in obj and "signature" in obj


LoopAuth = Literal["gateway", "api_key", "login"]


@dataclass(frozen=True, kw_only=True)
class LoopStatus:
    """这个 harness 此刻能不能跑（设置页展示）：装没装、凭据从哪来。"""

    installed: bool
    ready: bool | None  # None = 探测不出（命令行缺失、超时或输出认不出）
    auth: LoopAuth | None = None  # gateway = 经文本服务；api_key = 设置里的 API 密钥；login = 本机登录
    detail: str = ""  # 界面上的一句说明


@dataclass(frozen=True)
class CliOutput:
    returncode: int
    stdout: bytes
    stderr: bytes


type CliRunner = Callable[[Sequence[str]], Awaitable[CliOutput | None]]


async def run_cli(argv: Sequence[str], *, timeout: float = 10.0) -> CliOutput | None:
    """跑一条本机命令行（只用于探测登录状态，环境原样继承）；起不来或超时 → None。"""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError:
        logger.debug("cli probe could not start: %s", argv[0], exc_info=True)
        return None
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        logger.debug("cli probe timed out: %s", " ".join(argv[1:]))
        return None
    return CliOutput(proc.returncode if proc.returncode is not None else -1, out, err)


def find_cli(name: str, fallbacks: Sequence[str] = ()) -> str | None:
    """本机命令行的路径：先找 PATH，再找各工具的缺省安装位置（``~`` 展开）；找不到 → None。只看文件，不运行。"""
    found = shutil.which(name)
    if found:
        return found
    for candidate in fallbacks:
        path = Path(candidate).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_version(text: str) -> tuple[int, int, int] | None:
    """``--version`` 输出里的第一个 ``x.y.z``。"""
    m = _VERSION.search(text)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


class Stopwatch:
    """毫秒级耗时（SDK 的 duration 字段缺失时兜底）。"""

    def __init__(self) -> None:
        self._t0 = time.monotonic()

    def ms(self, reported: int | None = None) -> int:
        if reported is not None and reported >= 0:
            return reported
        return int((time.monotonic() - self._t0) * 1000)


__all__ = [
    "CliOutput",
    "CliRunner",
    "LoopAuth",
    "LoopStatus",
    "Stopwatch",
    "check_guards",
    "dump_message",
    "find_cli",
    "model_for",
    "output_invalid",
    "parse_version",
    "record_usage",
    "run_cli",
    "transcript_json",
]
