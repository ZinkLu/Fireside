"""Codex harness（``loop = "codex"``，可选依赖 ``fireside-agents[codex]``）。

经 Codex SDK 随包运行时（app-server）跑回合：一次 ``run`` = 一个新的 ephemeral thread 上的初始 turn
与至多一次修复 turn（回合结束即弃，INV-2；app-server 子进程随客户端上下文启停）。

- **隔离（INV-1）**：Codex 是编码代理，缺省会给模型 shell、看图、联网搜索、MCP、子代理等内置工具，
  并把工作目录的 ``AGENTS.md``、用户的技能 / 钩子 / 插件拼进上下文；只读沙箱仍能读整个文件系统
  （包括数据库里别的席位才看得见的东西）。所以每次 run：
  - 工作目录是一个回合即删的空临时目录；
  - 以 ``ISOLATION_OVERRIDES``（进程级 ``-c``）关掉全部内置工具与附加指令，并逐个停用用户配置里的
    MCP 服务器（``codex mcp list --json`` 枚举；``mcp_servers={}`` 只会合并、关不掉）；
  - 新模型的代码模式（JS ``exec``）、子代理协作、``apply_patch`` 等由**模型目录**按型号开启，功能开关
    关不掉：取同一环境下的 ``codex debug models``，按 ``CATALOG_PATCH`` 改写后经 ``model_catalog_json``
    交回（写在本回合的临时目录里）；
  - 配了 ``openai`` 密钥时另用一个空的临时 ``CODEX_HOME``，以密钥登录——用户的 Codex 配置完全不加载；
    没配密钥则沿用本机的 Codex 登录（ChatGPT 登录不能复制到别处，刷新令牌会失效），靠上面两条隔离；
  - 兜底：通知流里出现任何工具类条目（``ALLOWED_ITEM_TYPES`` 之外）立即中断并报错，不信任将来版本的缺省。
  模型实际收到的请求已用本地假 Responses 服务核对过（含 gpt-6.1-sol 这类代码模式型号）：没有任何工具，
  输入只有系统指令与提示词。
- **工具**：Codex 公开 SDK 没有进程内 Python 工具这一层，这个 harness **不带角色工具**——请求里有工具时
  记一条警告后照常干演（工具侧的上限、取消与记录都在中立工具里，缺的只是绑定层）。导演 / 旁白 / 总结
  这类本就无工具的角色不受影响；演员会少掉回想与独白（设置页的说明文案有讲）。
- **指令**：``base_instructions`` = 最终系统指令；``sandbox=read_only``；审批一律拒绝。
- **结构化输出**：``output_schema``（JSON Schema）交给 Codex 校验；``final_response`` 按对象解析，
  不合规走**一次**修复 turn（同会话续一段反馈），再失败则 ``E_MODEL_OUTPUT_INVALID``。
- **计量**：不走 ``Gateway.metered``，但同一条归因规则：一次 run = 账本一条（``_shared.record_usage``），
  密钥从 ``SecretsStore`` 取 ``openai``。Codex 不报价格，费用记为未知（``cost_unknown``）。
- **取消**：检查点在开始与每条通知；取消时中断 turn 并原样上抛。
- **转录**：通知与最终条目 dump 成 JSON；``agents.keep_thinking`` 控制剔除 reasoning 项。
- 模型只认 ``openai:<名字>`` 或裸名（``model_for``），别的提供方前缀直接拒绝。
- **登录探测**（``probe_auth``，设置页）：配了 ``openai`` 密钥即就绪；否则跑随包 CLI 的 ``codex login status``。

本文件是包里唯一 import ``openai_codex`` 的地方，且全部延迟到调用时。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_llm import Usage
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult
from fireside_agents.loops._shared import (
    CliRunner,
    LoopStatus,
    Stopwatch,
    check_guards,
    dump_message,
    model_for,
    output_invalid,
    record_usage,
    run_cli,
    transcript_json,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fireside_llm import Gateway

logger = logging.getLogger(__name__)

#: 进程级配置覆盖：关掉 Codex 的全部内置工具与附加上下文，模型只看到我们的系统指令与提示词。
#: 增删时用本地假 Responses 服务核对实际请求（``tools`` 必须为空）。
ISOLATION_OVERRIDES: tuple[str, ...] = (
    "features.shell_tool=false",
    "features.unified_exec=false",
    "features.view_image=false",
    "features.image_generation=false",
    "features.multi_agent=false",
    "features.goals=false",
    "features.apps=false",
    "features.plugins=false",
    "features.hooks=false",
    "features.browser_use=false",
    "features.computer_use=false",
    "features.memories=false",
    "features.skill_search=false",
    "features.tool_suggest=false",
    "features.sleep_tool=false",
    'web_search="disabled"',
    "project_doc_max_bytes=0",
    "skills.enabled=false",
    "skills.include_instructions=false",
    "tools.experimental_request_user_input.enabled=false",
    "tools.update_plan.enabled=false",
    "include_environment_context=false",
    "include_permissions_instructions=false",
    "include_apps_instructions=false",
    "include_collaboration_mode_instructions=false",
)

#: 模型目录里按型号开启工具的字段 → 改写后的值（参照目录里不带这些能力的 gpt-5.5 条目）。
CATALOG_PATCH: dict[str, object] = {  # 值是 JSON 标量/列表：原样写回目录
    "tool_mode": None,
    "multi_agent_version": None,
    "experimental_supported_tools": [],
    "supports_search_tool": False,
    "node_repl_disabled": True,
    "apply_patch_tool_type": None,
}

#: 通知流里允许出现的条目类型；其余（命令执行、MCP、联网、看图……）出现即中断（隔离兜底）。
ALLOWED_ITEM_TYPES = frozenset({"userMessage", "agentMessage", "reasoning", "contextCompaction"})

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


#: strict 结构化输出不收的关键字：缺省值（字段一律必填）与长度约束（解析时由 pydantic 校验，不合规走修复）。
_STRICT_DROP = frozenset({"default", "maxLength", "minLength"})


def _strict_schema(node: Any) -> Any:  # noqa: ANN401 - JSON Schema 节点：任意 JSON 值
    """pydantic 的 JSON Schema → OpenAI strict 结构化输出要的形状（Codex 的 ``output_schema`` 以 strict 发出）：
    每个对象 ``additionalProperties: false`` 且全部属性必填；可选字段本就是 ``anyOf [..., null]``，模型给 null。"""
    if isinstance(node, list):
        return [_strict_schema(v) for v in node]
    if not isinstance(node, dict):
        return node
    out = {k: _strict_schema(v) for k, v in node.items() if k not in _STRICT_DROP}
    if isinstance(out.get("properties"), dict):
        out["additionalProperties"] = False
        out["required"] = list(out["properties"])
    return out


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


def _check_item_allowed(item: Any) -> None:
    root = getattr(item, "root", item)
    kind = _value(getattr(root, "type", ""))
    if kind and kind not in ALLOWED_ITEM_TYPES:
        raise ProviderError(
            ErrorCode.E_PROVIDER_REJECTED,
            "Codex 试图使用未开放的内置能力，已中断",
            provider="codex",
            item_type=kind,
        )


def _observe_notification(notif: Any, observation: _CodexObservation, capture: LoopCapture, dumped: list[Any]) -> None:
    raw = notif.payload
    payload = dump_message(raw)
    method = getattr(notif, "method", None)
    if not str(method).lower().endswith("delta"):  # 流式增量不进转录：全文在 item/completed 里（一回合上百条）
        dumped.append({"method": method, "payload": payload})
    if method in ("item/started", "item/completed") and (started := getattr(raw, "item", None)) is not None:
        _check_item_allowed(started)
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


@dataclass(frozen=True)
class CodexLaunch:
    """一次 run 的 app-server 启动参数（隔离后的环境、临时工作目录与配置覆盖）。"""

    env: dict[str, str]
    cwd: str
    overrides: tuple[str, ...]


def _default_client(launch: CodexLaunch) -> Any:
    """默认客户端：每回合一个 ``AsyncCodex``（app-server 随上下文启停）。"""
    sdk = _codex_sdk()
    return sdk.AsyncCodex(
        config=sdk.CodexConfig(env=launch.env or None, cwd=launch.cwd, config_overrides=launch.overrides)
    )


async def _codex_cli(env: dict[str, str], cwd: str, args: tuple[str, ...]) -> bytes:
    """跑一次随包的 codex CLI（与 app-server 同一环境）；失败 → 拒绝运行（列不出配置就保证不了隔离）。"""
    from codex_cli_bin import bundled_codex_path

    proc = await asyncio.create_subprocess_exec(
        str(bundled_codex_path()),
        *args,
        cwd=cwd,
        env={**os.environ, **env},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE,
            "无法读取本机 Codex 的配置，不能保证隔离",
            provider="codex",
            command=" ".join(args),
            stderr=err.decode("utf-8", "replace")[-500:],
        )
    return out


def _cli_json(out: bytes, what: str) -> Any:  # noqa: ANN401 - CLI 输出的 JSON，形状由调用方检查
    try:
        return json.loads(out or b"null")
    except json.JSONDecodeError as exc:
        raise ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE, f"无法解析本机 Codex 的{what}，不能保证隔离", provider="codex"
        ) from exc


def _mcp_names(out: bytes) -> tuple[str, ...]:
    servers = _cli_json(out, "MCP 配置")
    if not isinstance(servers, list):
        raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "本机 Codex 的 MCP 配置形状不对", provider="codex")
    return tuple(str(s["name"]) for s in servers if isinstance(s, dict) and s.get("name"))


def _patched_catalog(out: bytes) -> str:
    """``codex debug models`` → 关掉按型号开启的工具后的目录 JSON。"""
    catalog = _cli_json(out, "型号列表")
    models = catalog.get("models") if isinstance(catalog, dict) else None
    if not isinstance(models, list) or not models:
        raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "本机 Codex 的型号列表为空", provider="codex")
    for m in models:
        if isinstance(m, dict):
            m.update(CATALOG_PATCH)
    return json.dumps(catalog, ensure_ascii=False)


#: ``-c`` 的键按点号切分、不认引号，所以只接受这种名字；别的名字停用不了 → 拒绝运行。
_MCP_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


def _mcp_overrides(names: tuple[str, ...]) -> tuple[str, ...]:
    bad = [n for n in names if not _MCP_NAME.fullmatch(n)]
    if bad:
        raise ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE,
            "本机 Codex 配置里有无法停用的 MCP 服务器名，不能保证隔离；请改名或为 Fireside 配置 openai 密钥",
            provider="codex",
            servers=bad,
        )
    return tuple(f"mcp_servers.{n}.enabled=false" for n in names)


async def probe_auth(gateway: Gateway, *, cli: CliRunner = run_cli) -> LoopStatus:
    """能不能跑（设置页）：配了 openai 密钥 → 用密钥（另起临时配置）；否则看本机 Codex 是否已登录。"""
    if gateway.secrets.get("openai"):
        return LoopStatus(
            installed=True,
            ready=True,
            auth="api_key",
            detail="使用已配置的 OpenAI API 密钥（另起一份临时的 Codex 配置）。",
        )
    try:
        from codex_cli_bin import bundled_codex_path

        path = str(bundled_codex_path())
    except Exception:  # noqa: BLE001 - 随包 CLI 缺失或残缺：报「探测不出」，不影响设置页
        logger.debug("bundled codex cli not found", exc_info=True)
        return LoopStatus(installed=True, ready=None, detail="找不到随包的 Codex 命令行，无法确认登录状态。")
    out = await cli((path, "login", "status"))
    if out is None:
        return LoopStatus(installed=True, ready=None, detail="无法确认本机 Codex 的登录状态。")
    if out.returncode != 0:
        return LoopStatus(
            installed=True,
            ready=False,
            detail="本机 Codex 尚未登录：在终端运行 codex login，或配置 OpenAI API 密钥。",
        )
    said = (out.stdout + out.stderr).decode("utf-8", "replace")
    via = "ChatGPT 账号" if "ChatGPT" in said else "API 钥匙" if "API key" in said else "本机配置"
    return LoopStatus(installed=True, ready=True, auth="login", detail=f"使用本机 Codex 登录（{via}）。")


class CodexLoop:
    """``loops`` 注册表里的 ``codex`` 实现；``client_factory`` 供测试注入假客户端。"""

    name = "codex"

    def __init__(
        self,
        gateway: Gateway,
        *,
        config: AgentsConfig | None = None,
        client_factory: Callable[[CodexLaunch], Any] | None = None,
        cli: Callable[[dict[str, str], str, tuple[str, ...]], Awaitable[bytes]] | None = None,
    ) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()
        self._client_factory = client_factory or _default_client
        self._cli = cli or _codex_cli

    async def _launch(self, scratch: str, api_key: str | None) -> CodexLaunch:
        """隔离的启动参数：有密钥 → 空的临时 ``CODEX_HOME``；否则沿用本机登录并逐个停用其 MCP 服务器。
        两种情况都换上改写过的模型目录。"""
        cwd = f"{scratch}/cwd"
        catalog_path = f"{scratch}/models.json"
        await asyncio.to_thread(_make_dirs, cwd, f"{scratch}/home")
        env: dict[str, str] = {}
        mcp: tuple[str, ...] = ()
        if api_key:
            env = {"CODEX_HOME": f"{scratch}/home", "OPENAI_API_KEY": api_key}
        else:
            mcp = _mcp_overrides(_mcp_names(await self._cli(env, cwd, ("mcp", "list", "--json"))))
        catalog = _patched_catalog(await self._cli(env, cwd, ("debug", "models")))
        await asyncio.to_thread(_write_text, catalog_path, catalog)
        overrides = (*ISOLATION_OVERRIDES, *mcp, f"model_catalog_json={json.dumps(catalog_path)}")
        return CodexLaunch(env=env, cwd=cwd, overrides=overrides)

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        check_guards(request.purpose)
        model = model_for(request.ctx.model_override, "openai", "Codex")
        if request.tools:
            logger.warning(
                "codex loop has no tool binding; dropping %d tool(s) for %s", len(request.tools), request.name
            )
        schema = _strict_schema(request.output_type.model_json_schema())
        api_key = self.gateway.secrets.get("openai")

        watch = Stopwatch()
        dumped: list[Any] = []
        outcome = "failed"
        output: OutT | None = None
        repaired = False
        result: _CodexTurn | None = None
        scratch: str = await asyncio.to_thread(_scratch_dir)
        try:
            launch = await self._launch(scratch, api_key)
            async with self._client_factory(launch) as client:
                if api_key:
                    await client.login_api_key(api_key)
                request.deps.check_cancel()
                thread = await client.thread_start(
                    base_instructions=request.instructions,
                    cwd=launch.cwd,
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
            await asyncio.to_thread(shutil.rmtree, scratch, True)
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
            for item in items:
                _check_item_allowed(item)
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


def _scratch_dir() -> str:
    return tempfile.mkdtemp(prefix="fireside-codex-")


def _write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _make_dirs(*paths: str) -> None:
    for p in paths:
        os.makedirs(p, mode=0o700, exist_ok=True)


__all__ = ["ALLOWED_ITEM_TYPES", "CATALOG_PATCH", "ISOLATION_OVERRIDES", "CodexLaunch", "CodexLoop", "probe_auth"]
