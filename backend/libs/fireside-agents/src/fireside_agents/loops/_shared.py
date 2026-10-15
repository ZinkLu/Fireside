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
import math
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
    from collections.abc import Awaitable, Callable, Iterable, Sequence

    from fireside_llm import CallContext, Gateway, Usage

    from fireside_agents.loop import ToolNames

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


# ------------------------------------------------------------ 工具（22-tool-layer §3.4）
class ToolGuard:
    """外部引擎共用的工具兜底：越界、就绪与步数，各引擎只负责把协议里看到的东西喂进来。

    - **越界**：协议解析看到的每个工具调用都过 ``classify``：本回合目录里的工具 → 规范名；「允许出现」的
      引擎自带工具 → None；其余一律中断（``E_PROVIDER_REJECTED``），不信任将来版本的缺省。
      回调里不便抛异常的（ACP 的读循环）用 ``admits`` 判定、``rejection`` 造异常，在下一个检查点抛出。
    - **就绪**（D4）：每次模型响应调 ``require_tools``——本回合有工具而宿主还没被拉过工具列表 → 引擎没加载
      Fireside 的工具，中断（``E_PROVIDER_UNAVAILABLE``），不再不带工具照跑。
    - **步数**：引擎没有对应配置时，按模型响应数兜底（``check_steps``，上限 ``max_tool_calls + 3``）。
    """

    def __init__(
        self,
        names: ToolNames,
        own: Iterable[str],
        *,
        allowed: Iterable[str] = (),
        provider: str,
        title: str,
        listed: asyncio.Event | None = None,
    ) -> None:
        self.names = names
        self.own = frozenset(own)
        self.allowed = frozenset(allowed)
        self.provider = provider
        self.title = title
        self.listed = listed  # 宿主的「有客户端拉过工具列表」；None = 本回合不登记工具，不查就绪

    def admits(self, reported: str) -> bool:
        """是不是本回合的工具，或允许出现的引擎自带工具（不抛异常）。"""
        name = self.names.canonical(reported)
        return (name is not None and name in self.own) or reported in self.allowed

    def rejection(self, reported: str) -> ProviderError:
        return ProviderError(
            ErrorCode.E_PROVIDER_REJECTED,
            f"{self.title} 试图使用未开放的内置能力，已中断",
            provider=self.provider,
            tool=reported,
        )

    def classify(self, reported: str) -> str | None:
        name = self.names.canonical(reported)
        if name is not None and name in self.own:
            return name
        if reported in self.allowed:
            return None
        raise self.rejection(reported)

    def tools_ready(self) -> bool:
        return self.listed is None or self.listed.is_set()

    def require_tools(self) -> None:
        if not self.tools_ready():
            raise tools_not_loaded(self.provider, self.title)

    def check_steps(self, responses: int, max_tool_calls: int, *, model: str, purpose: str) -> None:
        if responses > max_tool_calls + 3:
            raise steps_exceeded(self.provider, model, purpose, max_tool_calls + 3)


def tools_not_loaded(provider: str, title: str) -> ProviderError:
    """就绪兜底（D4）：第一次模型响应到达时本回合有工具而宿主没被拉过工具列表。"""
    return ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        f"{title} 没有加载 Fireside 的工具，已中断",
        provider=provider,
    )


def steps_exceeded(provider: str, model: str, purpose: str, limit: int) -> ProviderError:
    """步数兜底：与内置引擎超出 ``request_limit`` 时同一个错误码与说法（``fireside_llm._pai``）。"""
    return ProviderError(
        ErrorCode.E_MODEL_OUTPUT_INVALID,
        "没有在限定的步数内得到结果",
        provider=provider,
        model=model,
        purpose=purpose,
        errors=[f"模型响应超过 {limit} 次"],
    )


#: 客户端 MCP 工具超时相对宿主超时的余量（秒）：客户端先放弃会让宿主白写（§3.4 第 5 条）。
CLIENT_TOOL_TIMEOUT_MARGIN_S = 30.0


def client_tool_timeout_s(host_timeout_s: float) -> int:
    """引擎客户端的单次工具超时（秒，向上取整）：宿主超时 + 余量。"""
    return math.ceil(host_timeout_s + CLIENT_TOOL_TIMEOUT_MARGIN_S)


def client_tool_timeout_ms(host_timeout_s: float) -> int:
    """同上，毫秒（Claude Code 的 ``MCP_TOOL_TIMEOUT``、OpenCode 与 Kimi 的 server 配置都以毫秒计）。"""
    return client_tool_timeout_s(host_timeout_s) * 1000


__all__ = [
    "CLIENT_TOOL_TIMEOUT_MARGIN_S",
    "CliOutput",
    "CliRunner",
    "LoopAuth",
    "LoopStatus",
    "Stopwatch",
    "ToolGuard",
    "check_guards",
    "client_tool_timeout_ms",
    "client_tool_timeout_s",
    "dump_message",
    "find_cli",
    "model_for",
    "output_invalid",
    "parse_version",
    "record_usage",
    "run_cli",
    "steps_exceeded",
    "tools_not_loaded",
    "transcript_json",
]
