"""Antigravity harness（``loop = "antigravity"``，可选依赖 ``fireside-agents[antigravity]``）。

经 Antigravity SDK（``google-antigravity``，随包的 ``localharness`` 运行时）跑回合：一次 ``run`` = 一个新会话上的
初始回合与至多一次修复回合，运行时与临时目录随回合结束而弃（INV-2）。

- **隔离（INV-1）**：Antigravity 是编码代理，缺省给模型读写文件、shell、联网、生成图片、子代理等内置工具；
  运行时的数据目录缺省是 ``~/.gemini/antigravity``（与 Antigravity 编辑器共用，里面有它的 brain 记录）。每次 run：
  - ``app_data_dir`` / ``save_dir`` / 工作目录 / 运行时的 ``HOME`` 都指向回合即删的临时目录；
  - ``CustomSystemInstructions`` 整体替换内置系统指令：只有最终系统指令，外加一句「用 finish 交结果」；
  - 内置工具只留交结构化结果的 ``finish``，子代理关掉；策略先全部拒绝，再只放行本回合工具与 ``finish``；
    不带技能、钩子、触发器与 MCP 服务器；``vertex=False``（不让环境变量悄悄换成 Vertex）；
  - 兜底：步骤里出现本回合工具与 ``finish`` 以外的工具调用即中断（``E_PROVIDER_REJECTED``）。关掉的内置工具
    运行时本身也不认（模型硬调会得到「未知工具」）。
  实际发给模型的请求已用本地假 Gemini 服务核对：工具只有 ``finish`` 与本回合工具，系统指令只有我们的内容（运行时
  包一层 ``<System>``），用户消息外附运行时的一条本地时间。
- **工具**：中立工具以 ``ToolWithSchema``（中立目录的 JSON Schema）交给 SDK，在本进程里执行；
  上限、取消与记录都在中立工具里。运行时会给每个工具加两个说明参数（``toolAction`` / ``toolSummary``），
  调用前自己去掉；这里另按 schema 只转交声明过的参数。
- **结构化输出**：非流式时 ``response_schema`` 成为 ``finish`` 的参数 schema，直接取 ``structured_output``；
  流式时关闭 finish，按 schema 输出 JSON 文本，逐步转发原生 TEXT_RESPONSE，再校验完整结果；
  模型没调 ``finish`` 时回退解析最后的文本，仍不合规在同一会话修复**一次**，再失败 ``E_MODEL_OUTPUT_INVALID``。
- **计量**：一次 run = 账本一条（``_shared.record_usage``）。用量取会话累计（``conversation.total_usage``，Gemini
  口径：缓存命中含在 prompt 里，思考 token 另报）：输入 = prompt，输出 = candidates + thoughts；累计值每涨一次
  计一次模型响应。费用按网关目录里 ``google:<模型>`` 的价格估算（models.dev，缓存命中按缓存读取价），目录不认识
  或价格未知 → ``cost_unknown``。
- **登录**：Gemini API 密钥，取 ``SecretsStore`` 的 ``gemini``（环境变量 ``GEMINI_API_KEY`` 或 secrets.yaml）。
  Antigravity 命令行的 Google 账号登录 SDK 用不了。
- **模型**：``google:<名字>`` 或裸名（``model_for``）；没指定用 SDK 的缺省（``DEFAULT_MODEL``）。
- **取消**：开始与每个步骤检查一次；取消时 ``conversation.cancel()`` 后原样上抛。
- **错误**：运行时报错（密钥无效、配额用尽……）→ ``E_PROVIDER_REJECTED`` 带原话；
  配置不成立或没有密钥 → ``E_PROVIDER_UNAVAILABLE``。
- **转录**：完成的步骤（状态 DONE / ERROR）dump 成 JSON；``agents.keep_thinking`` 控制剔除思考步骤与
  ``thinking`` 字段。
- **登录探测**（``probe_auth``，设置页）：配了 ``gemini`` 密钥即就绪，否则提示怎么配。

本文件是包里唯一 import ``google.antigravity`` 的地方，且全部延迟到调用时。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_kernel.money import cost_from_tokens
from fireside_llm import Usage
from fireside_llm.structured import repair_message, schema_instruction, validate_output
from pydantic import BaseModel

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult, LoopTool
from fireside_agents.loops._shared import (
    LoopStatus,
    Stopwatch,
    check_guards,
    dump_message,
    model_for,
    output_invalid,
    record_usage,
    transcript_json,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator

    from fireside_llm import Gateway, ModelSpec

    from fireside_agents.tools import TurnDeps

logger = logging.getLogger(__name__)

PROVIDER = "google"  # 模型 id 的命名空间（google:<名字>），也是 models.dev 里的提供方
KEY_NAME = "gemini"  # SecretsStore 里的密钥名（环境变量 GEMINI_API_KEY）
FINISH_TOOL = "finish"
#: 接在最终系统指令后面：finish 是运行时交结构化结果的唯一途径，它自带的说明是给编码任务写的。
FINISH_INSTRUCTION = "\n\n完成时调用 finish 工具交出结果：它的参数就是要求的结果对象，不要另写一段文字。"
#: 每次 run 的模型调用上限 = (工具上限 + 这个余量) × 2（初始回合与修复回合共用一份预算）。
MODEL_CALL_HEADROOM = 3


def _sdk() -> Any:
    import google.antigravity

    return google.antigravity


# ------------------------------------------------------------ 配置
def _sdk_tool(tool: LoopTool, deps: TurnDeps) -> Any:
    """中立工具 → SDK 的 ``ToolWithSchema``：schema 以中立目录为准，只转交声明过的参数。"""
    from google.antigravity.tools.tool_runner import ToolWithSchema

    declared = frozenset((tool.parameters.get("properties") or {}).keys())

    async def call(**kwargs: Any) -> str:
        args = {k: v for k, v in kwargs.items() if k in declared}
        result = await tool.func(deps, **args)
        return "\n".join(result) if isinstance(result, list) else result

    wrapped = ToolWithSchema(call, dict(tool.parameters))
    wrapped.__name__ = tool.name
    wrapped.__doc__ = tool.description
    return wrapped


@dataclass(frozen=True)
class AntigravityDirs:
    """一次 run 的临时目录：运行时数据、存档、工作目录与运行时的 HOME。"""

    data: Path
    save: Path
    cwd: Path
    home: Path

    @classmethod
    def under(cls, scratch: Path) -> AntigravityDirs:
        return cls(data=scratch / "data", save=scratch / "save", cwd=scratch / "cwd", home=scratch / "home")


def build_config(
    request: LoopRequest[Any], *, model: str | None, api_key: str, dirs: AntigravityDirs, schema: dict[str, Any]
) -> Any:
    """隔离后的 ``LocalAgentConfig``（见模块说明）。"""
    sdk = _sdk()
    from google.antigravity.hooks import policy
    from google.antigravity.types import BudgetConfig

    names = [t.name for t in request.tools]
    streaming = request.on_output is not None
    # finish 只提供完成后的对象，无法流式读取参数；文本模式才能消费原生正文增量。
    output_instruction = f"\n\n{schema_instruction(schema)}" if streaming else FINISH_INSTRUCTION
    return sdk.LocalAgentConfig(
        model=model,
        api_key=api_key,
        vertex=False,
        system_instructions=sdk.CustomSystemInstructions(text=request.instructions + output_instruction),
        capabilities=sdk.CapabilitiesConfig(
            enabled_tools=[] if streaming else [sdk.BuiltinTools.FINISH], enable_subagents=False
        ),
        tools=[_sdk_tool(t, request.deps) for t in request.tools],
        policies=[
            policy.deny_all(),
            *(policy.allow(n) for n in names),
            *([] if streaming else [policy.allow(FINISH_TOOL)]),
        ],
        response_schema=None if streaming else schema,
        budget_config=BudgetConfig(max_model_calls=(request.max_tool_calls + MODEL_CALL_HEADROOM) * 2),
        app_data_dir=str(dirs.data),
        save_dir=str(dirs.save),
        workspaces=[str(dirs.cwd)],
        env={"HOME": str(dirs.home)},
    )


def _default_agent(config: Any) -> Any:
    return _sdk().Agent(config)


# ------------------------------------------------------------ 用量
@dataclass(frozen=True)
class _Tokens:
    """会话累计用量（Gemini 口径）：``prompt`` 已含 ``cached``；``output`` = candidates + thoughts。"""

    prompt: int
    cached: int
    output: int
    total: int


def _tokens_of(usage: Any) -> _Tokens | None:
    if usage is None:
        return None

    def take(key: str) -> int:
        return int(getattr(usage, key, 0) or 0)

    prompt = take("prompt_token_count")
    output = take("candidates_token_count") + take("thoughts_token_count")
    return _Tokens(
        prompt=prompt,
        cached=min(take("cached_content_token_count"), prompt),
        output=output,
        total=take("total_token_count") or prompt + output,
    )


def _priced(tokens: _Tokens, spec: ModelSpec | None) -> Usage:
    """累计用量 → ``Usage``；目录认识该模型且价格已知时估算费用（缓存命中按缓存读取价，没有就按输入价）。"""
    if spec is None or not spec.price_known:
        return Usage(tokens_in=tokens.prompt, tokens_out=tokens.output, cost_unknown=True)
    cache_price = spec.info.price_cache_read if spec.info and spec.info.price_cache_read is not None else spec.price_in
    cost = (
        cost_from_tokens(tokens.prompt - tokens.cached, spec.price_in)
        + cost_from_tokens(tokens.cached, cache_price)
        + cost_from_tokens(tokens.output, spec.price_out)
    )
    return Usage(tokens_in=tokens.prompt, tokens_out=tokens.output, cost_usd_micros=cost)


def _spec_for(gateway: Gateway, model: str) -> ModelSpec | None:
    """网关目录里的 ``google:<模型>``：外部命名空间登记过时按 models.dev 补价格；认不出 → None。"""
    model_id = f"{PROVIDER}:{model}"
    spec = gateway.catalog.get(model_id)
    if spec is not None:
        return spec
    try:
        return gateway.catalog.require(model_id)
    except ValidationError:
        return None


# ------------------------------------------------------------ 回合
@dataclass
class _Turn:
    """一个回合里观察到的结果：finish 交的结构化输出、最后一段给用户的文本、终止原因。"""

    structured: Any = None
    finished: bool = False
    text: str = ""
    stop: str = ""


@dataclass
class _Run:
    """一次 run 跨回合的状态：放行的工具、计价规格、已计到的累计 token。"""

    allowed: frozenset[str]
    spec: ModelSpec | None
    tokens_seen: int = 0
    dumped: list[Any] = field(default_factory=list)


def _value(value: object) -> str:
    return str(getattr(value, "value", value))


def _check_tools(step: Any, allowed: frozenset[str]) -> None:
    for call in getattr(step, "tool_calls", None) or ():
        name = _value(getattr(call, "name", ""))
        if name not in allowed:
            raise ProviderError(
                ErrorCode.E_PROVIDER_REJECTED,
                "Antigravity 试图使用未开放的内置能力，已中断",
                provider="antigravity",
                tool=name,
            )


def _dump_step(step: Any) -> Any:
    dump = getattr(step, "model_dump", None)
    if callable(dump):
        return dump(mode="json", exclude={"usage_metadata", "content_delta", "thinking_delta"}, exclude_defaults=True)
    return dump_message(step)


def _without_thinking(dumped: list[Any]) -> list[Any]:
    kept = [d for d in dumped if not (isinstance(d, dict) and str(d.get("type", "")).upper() == "THINKING")]
    return [{k: v for k, v in d.items() if k != "thinking"} if isinstance(d, dict) else d for d in kept]


class AntigravityLoop:
    """``loops`` 注册表里的 ``antigravity`` 实现；``agent_factory`` 供测试注入假的 Agent。"""

    name = "antigravity"

    def __init__(
        self,
        gateway: Gateway,
        *,
        config: AgentsConfig | None = None,
        agent_factory: Callable[[Any], Any] | None = None,
    ) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()
        self._agent_factory = agent_factory or _default_agent

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        check_guards(request.purpose)
        requested = model_for(request.ctx.model_override, PROVIDER, "Antigravity")
        api_key = self.gateway.secrets.get(KEY_NAME)
        model = requested or _default_model()
        schema = request.output_type.model_json_schema()
        run = _Run(
            allowed=frozenset(
                {*(t.name for t in request.tools), *(() if request.on_output is not None else (FINISH_TOOL,))}
            ),
            spec=_spec_for(self.gateway, model),
        )

        watch = Stopwatch()
        outcome = "failed"
        output: OutT | None = None
        repaired = False
        scratch = Path(await asyncio.to_thread(_scratch_dir))
        try:
            if not api_key:
                raise ProviderError(
                    ErrorCode.E_PROVIDER_UNAVAILABLE,
                    "Antigravity 需要 Gemini API 密钥：设置环境变量 GEMINI_API_KEY，或写进 secrets.yaml 的 gemini 项",
                    provider="antigravity",
                )
            dirs = AntigravityDirs.under(scratch)
            await asyncio.to_thread(_make_dirs, dirs)
            config = build_config(request, model=requested, api_key=api_key, dirs=dirs, schema=schema)
            request.deps.check_cancel()
            async with _translated(), self._agent_factory(config) as agent:
                conversation = agent.conversation
                turn = await self._turn(conversation, request.prompt, request, run, capture)
                output, errors = self._parse(turn, request.output_type)
                if output is None:
                    repaired = True
                    logger.info("antigravity repairing output for %s", request.name)
                    feedback = _repair_prompt(errors, schema, streaming=request.on_output is not None)
                    turn = await self._turn(conversation, feedback, request, run, capture)
                    output, errors2 = self._parse(turn, request.output_type)
                    if output is None:
                        raise output_invalid(
                            "antigravity", model, request.purpose, [*_messages(errors), *_messages(errors2)]
                        )
            outcome = "repaired" if repaired else "ok"
        finally:
            await asyncio.to_thread(shutil.rmtree, scratch, True)
            if (exc := sys.exc_info()[1]) is not None:
                outcome = (
                    "cancelled"
                    if isinstance(exc, asyncio.CancelledError)
                    or isinstance(exc, DomainError)
                    and exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED)
                    else "failed"
                )
            if capture.usage is not None:
                capture.usage = replace(capture.usage, model=model, latency_ms=watch.ms())
            kept = run.dumped if self.config.keep_thinking else _without_thinking(run.dumped)
            capture.messages_json = (
                transcript_json(kept, keep_thinking=self.config.keep_thinking) if self.config.keep_messages else None
            )
            await record_usage(
                self.gateway,
                purpose=request.purpose,
                ctx=request.ctx,
                provider="antigravity",
                model=model,
                outcome=outcome,
                usage=capture.usage,
            )
        if output is None:  # pragma: no cover - 成功路径必有输出；失败路径上面已经抛出
            raise RuntimeError(f"loop {self.name} finished without output")
        return LoopResult(
            output=output, requests=capture.requests, usage=capture.usage, messages_json=capture.messages_json
        )

    async def _turn(
        self,
        conversation: Any,
        prompt: str,
        request: LoopRequest[Any],
        run: _Run,
        capture: LoopCapture,
    ) -> _Turn:
        """发一条消息并消费到回合结束：取消、隔离兜底、转录、用量与结果随步骤收集。"""
        request.deps.check_cancel()
        await conversation.send(prompt)
        turn = _Turn()
        responses = 0
        steps: AsyncIterator[Any] = conversation.receive_steps()
        try:
            async for step in steps:
                request.deps.check_cancel()
                _check_tools(step, run.allowed)
                status = _value(getattr(step, "status", ""))
                if status in ("DONE", "ERROR"):
                    run.dumped.append(_dump_step(step))
                kind = _value(getattr(step, "type", ""))
                if (
                    request.on_output is not None
                    and kind == "TEXT_RESPONSE"
                    and _value(getattr(step, "source", "")) == "MODEL"
                    and isinstance(getattr(step, "content", None), str)
                ):
                    request.on_output(step.content)
                if kind == "FINISH" and status == "DONE":
                    turn.finished = True
                    turn.structured = getattr(step, "structured_output", None)
                elif (
                    kind == "TEXT_RESPONSE"
                    and status == "DONE"
                    and _value(getattr(step, "source", "")) == "MODEL"
                    and getattr(step, "content", "")
                ):
                    turn.text = step.content
                tokens = _tokens_of(getattr(conversation, "total_usage", None))
                if tokens is not None and tokens.total > run.tokens_seen:  # 累计值涨了 = 又完成了一次模型调用
                    run.tokens_seen = tokens.total
                    capture.usage = _priced(tokens, run.spec)
                    responses += 1
                    capture.requests += 1
        except BaseException:
            with contextlib.suppress(Exception):
                await conversation.cancel()
            raise
        finally:
            if responses == 0:  # 没报用量的回合也至少发过一次请求
                capture.requests += 1
        turn.stop = _value(getattr(conversation, "_last_turn_stop_reason", ""))
        return turn

    def _parse[OutT: BaseModel](self, turn: _Turn, output_type: type[OutT]) -> tuple[OutT | None, list[dict[str, str]]]:
        """finish 交的结构化输出优先；没调 finish 时解析最后的文本。返回 (输出, 错误列表)。"""
        if turn.finished and turn.structured is not None:
            text = turn.structured if isinstance(turn.structured, str) else json.dumps(turn.structured)
        elif turn.text:
            text = turn.text
        else:
            reason = f"（终止原因：{turn.stop}）" if turn.stop and turn.stop != "UNSPECIFIED" else ""
            return None, [{"loc": "$", "msg": f"回合没有交出结果{reason}"}]
        parsed, errors = validate_output(text, output_type)
        return (parsed if isinstance(parsed, output_type) else None), errors


@contextlib.asynccontextmanager
async def _translated() -> AsyncGenerator[None]:
    """SDK 的异常 → 领域错误（原话带上）；我们自己的错误原样上抛。"""
    from google.antigravity.types import AntigravityConnectionError, AntigravityValidationError

    try:
        yield
    except AntigravityValidationError as exc:
        raise ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE, f"Antigravity 的配置不成立：{exc}", provider="antigravity"
        ) from exc
    except AntigravityConnectionError as exc:
        raise ProviderError(
            ErrorCode.E_PROVIDER_REJECTED, f"Antigravity 运行出错：{exc}", provider="antigravity"
        ) from exc


def _repair_prompt(errors: list[dict[str, str]], schema: dict[str, Any], *, streaming: bool = False) -> str:
    return repair_message(errors, schema) + ("" if streaming else "\n请调用 finish 工具交出结果。")


def _messages(errors: list[dict[str, str]]) -> list[str]:
    return [f"{e['loc']}: {e['msg']}" for e in errors]


def _default_model() -> str:
    from google.antigravity.models import DEFAULT_MODEL

    return DEFAULT_MODEL


def _scratch_dir() -> str:
    return tempfile.mkdtemp(prefix="fireside-antigravity-")


def _make_dirs(dirs: AntigravityDirs) -> None:
    for d in (dirs.data, dirs.save, dirs.cwd, dirs.home):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)


# ------------------------------------------------------------ 探测
async def probe_auth(gateway: Gateway) -> LoopStatus:
    """能不能跑（设置页）：只看有没有 Gemini API 密钥，不发请求。"""
    if gateway.secrets.get(KEY_NAME):
        return LoopStatus(
            installed=True,
            ready=True,
            auth="api_key",
            detail=f"使用已配置的 Gemini API 密钥；未在 Agent 设置里指定时用 {_default_model()}。",
        )
    return LoopStatus(
        installed=True,
        ready=False,
        detail="还没有 Gemini API 密钥：设置环境变量 GEMINI_API_KEY，或写进 secrets.yaml 的 gemini 项。",
    )


__all__ = [
    "FINISH_INSTRUCTION",
    "FINISH_TOOL",
    "PROVIDER",
    "KEY_NAME",
    "AntigravityDirs",
    "AntigravityLoop",
    "build_config",
    "probe_auth",
]
