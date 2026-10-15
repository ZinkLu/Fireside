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
  - 沿用本机的 Codex 登录（ChatGPT 登录不能复制到别处，刷新令牌会失效），不转交 Fireside 保存的密钥；
  - 兜底：通知流里出现任何工具类条目（``ALLOWED_ITEM_TYPES`` 之外、也不是本回合工具桥的调用）立即中断并报错，
    不信任将来版本的缺省。
  模型实际收到的请求已用本地假 Responses 服务核对过（含 gpt-6.1-sol 这类代码模式型号）：没有任何内置工具，
  输入只有系统指令与提示词。
- **工具**：Codex 公开 SDK 没有进程内 Python 工具这一层，角色工具走工具桥（``_mcp_bridge``，与 Kimi Code /
  OpenCode 同一个）：本回合的中立工具经 ``thread_start(config=…)`` 交成 thread 级的 stdio MCP 服务器
  ``fireside``（令牌经 JSON-RPC 交给 app-server，不进任何命令行），``enabled_tools`` 只列本回合工具，
  ``default_tools_approval_mode = "approve"``——审批策略是 never，不放行的 MCP 调用一律失败。工具侧的
  上限、取消与记录都在工具宿主（``tool_host.ToolHost``）里。用户自己的 Codex 配置里若也有叫 ``fireside`` 的 MCP 服务器，
  两份配置会合并，拒绝运行。模型看到的是命名空间工具 ``mcp__fireside.<工具>``，外加 Codex 关不掉的三个 MCP 资源工具
  （``RESOURCE_TOOLS``，允许出现但只能指向工具桥）：能连上的只有工具桥，桥上没有资源；指向别的服务器的调用照样中断。
  客户端的单次工具超时（``tool_timeout_sec``，Codex 缺省 60 秒）设为不短于宿主的单次超时。
  就绪兜底（D4）：第一次模型响应（模型产出的条目或用量累计上涨）时本回合有工具而宿主没被拉过工具列表 → 中断；
  步数兜底（Codex 没有对应配置）：一个 turn 里模型响应数超过 ``max_tool_calls + 3`` 即中断。
- **指令**：``base_instructions`` = 最终系统指令；``sandbox=read_only``；审批一律拒绝。
- **结构化输出**：``output_schema``（JSON Schema）交给 Codex 校验；``final_response`` 按对象解析，
  不合规走**一次**修复 turn（同会话续一段反馈），再失败则 ``E_MODEL_OUTPUT_INVALID``。
- **计量**：不走 ``Gateway.metered``，但同一条归因规则：一次 run = 账本一条（``_shared.record_usage``），
  密钥从 ``SecretsStore`` 取 ``openai``。用量取 ``thread/tokenUsage/updated`` 的 thread 累计值：
  ``input_tokens`` 已含缓存命中、``output_tokens`` 已含推理（真实运行里 ``total_tokens`` 恒等于两者之和），
  累计值每涨一次 = 一次模型响应（工具往返各算一次）。实际用的模型开 thread 后读回（没指定时是 Codex 自选的，
  改道通知 ``model/rerouted`` 跟着换），提供方是 ``openai`` 时按网关目录里该模型的价格估算费用（缓存命中按
  缓存读取价），目录不认识或价格未知 → ``cost_unknown``。ChatGPT 登录时这是按 API 价格的估算，与 Claude Code
  在订阅登录下报的费用同一口径。
- **取消**：检查点在开始、每条通知与流结束后（桥上工具与通知流并行）；取消时中断 turn 并原样上抛。
- **转录**：通知与最终条目 dump 成 JSON；``agents.keep_thinking`` 控制剔除 reasoning 项。
- 模型只认 ``openai:<名字>`` 或裸名（``model_for``），别的提供方前缀直接拒绝。
- **登录探测**（``probe_auth``，设置页）：读取随包 CLI 的 ``codex login status``，不转交网关密钥。

本文件是包里唯一 import ``openai_codex`` 的地方，且全部延迟到调用时。
"""

from __future__ import annotations

import asyncio
import contextlib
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
from fireside_kernel.money import cost_from_tokens
from fireside_llm import Usage
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult, PrefixedToolNames
from fireside_agents.loops._mcp_bridge import SERVER_NAME, McpBridge
from fireside_agents.loops._shared import (
    CliRunner,
    LoopStatus,
    Stopwatch,
    ToolGuard,
    check_guards,
    client_tool_timeout_s,
    dump_message,
    model_for,
    output_invalid,
    record_usage,
    run_cli,
    transcript_json,
)
from fireside_agents.tool_host import ToolHost

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fireside_llm import Gateway, ModelSpec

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

#: 通知流里允许出现的条目类型；其余（命令执行、联网、看图……）出现即中断（隔离兜底）。
ALLOWED_ITEM_TYPES = frozenset({"userMessage", "agentMessage", "reasoning", "contextCompaction"})
#: MCP 调用条目：只有本回合工具桥里的工具放行。
TOOL_ITEM_TYPE = "mcpToolCall"
#: 只要配了 MCP 服务器，Codex 就附带这三个资源工具（关不掉；条目里 ``server`` 是 ``codex``）。能连上的只有
#: 工具桥（用户的 MCP 服务器都已停用），桥上没有资源，模型拿到的是空列表。不指定服务器或指向工具桥的放行，
#: 指向别处的照样中断。
RESOURCE_TOOLS = frozenset({"list_mcp_resources", "list_mcp_resource_templates", "read_mcp_resource"})
_RESOURCE_SERVER = "codex"
#: 模型产出的条目（出现即说明模型已经响应过一次，用于就绪兜底）。
_RESPONSE_ITEM_TYPES = frozenset({"agentMessage", "reasoning", TOOL_ITEM_TYPE})
#: 模型看到的工具名：命名空间 ``mcp__fireside`` 下的规范名（调用条目报 ``server`` 与 ``tool`` 两个字段）。
TOOL_NAMES = PrefixedToolNames(f"mcp__{SERVER_NAME}.")
#: 工具桥的 MCP 服务器启动时限（秒）；中继只是接到本机端口，正常几十毫秒。
MCP_STARTUP_TIMEOUT = 15


def _codex_sdk() -> Any:
    import openai_codex

    return openai_codex


@dataclass(frozen=True)
class _Tokens:
    """Codex 报的 thread 累计用量。``input`` 已含 ``cached``，``output`` 已含推理。"""

    input: int
    cached: int
    output: int
    total: int


def _tokens_of(usage: Any) -> _Tokens | None:  # noqa: ANN401 - SDK 的 ThreadTokenUsage 或同形状的 dict
    total = usage.get("total") if isinstance(usage, dict) else getattr(usage, "total", None)
    if total is None:
        return None

    def take(key: str) -> int:
        value = total.get(key, 0) if isinstance(total, dict) else getattr(total, key, 0)
        return int(value or 0)

    tokens_in, tokens_out = take("input_tokens"), take("output_tokens")
    return _Tokens(
        input=tokens_in,
        cached=min(take("cached_input_tokens"), tokens_in),
        output=tokens_out,
        total=take("total_tokens") or tokens_in + tokens_out,
    )


def _priced(tokens: _Tokens, spec: ModelSpec | None) -> Usage:
    """累计用量 → ``Usage``；目录认识该模型且价格已知时估算费用（缓存命中按缓存读取价，没有就按输入价）。"""
    if spec is None or not spec.price_known:
        return Usage(tokens_in=tokens.input, tokens_out=tokens.output, cost_unknown=True)
    cache_price = spec.info.price_cache_read if spec.info and spec.info.price_cache_read is not None else spec.price_in
    cost = (
        cost_from_tokens(tokens.input - tokens.cached, spec.price_in)
        + cost_from_tokens(tokens.cached, cache_price)
        + cost_from_tokens(tokens.output, spec.price_out)
    )
    return Usage(tokens_in=tokens.input, tokens_out=tokens.output, cost_usd_micros=cost)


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
    """一次通知流里已经观察到的终态、条目、累计用量与模型响应数。"""

    completed: Any = None
    items: list[Any] = field(default_factory=list)
    usage: Any = None
    responses: int = 0


@dataclass
class _CodexRun:
    """一次 run 跨 turn 的状态：工具兜底、步数上限、实际用的模型与计价规格、已计到的累计 token。"""

    gateway: Gateway
    guard: ToolGuard
    max_tool_calls: int
    purpose: str
    model: str | None = None  # Codex 实际用的模型（thread 读回；改道后跟着换）
    provider: str | None = None
    spec: ModelSpec | None = None
    tokens_seen: int = 0

    def use_model(self, model: str | None, provider: str | None) -> None:
        if not model:
            return
        self.model, self.provider = model, provider or self.provider
        self.spec = self.gateway.catalog.get(f"openai:{model}") if self.provider in (None, "openai") else None


def _bridge_resource_call(root: Any) -> bool:  # noqa: ANN401 - SDK 的 McpToolCallThreadItem
    """Codex 自带的资源工具是否只碰得到工具桥：不指定服务器，或指向工具桥（桥上没有资源）。"""
    server, tool = getattr(root, "server", None), getattr(root, "tool", None)
    if server != _RESOURCE_SERVER or tool not in RESOURCE_TOOLS:
        return False
    args = getattr(root, "arguments", None)
    target = args.get("server") if isinstance(args, dict) else None
    return target == SERVER_NAME or (target is None and tool != "read_mcp_resource")


def _check_item_allowed(item: Any, guard: ToolGuard) -> None:  # noqa: ANN401 - SDK 的 ThreadItem 或同形状对象
    """越界兜底：MCP 调用只放行本回合的桥上工具与只碰得到工具桥的资源工具，别的工具类条目一律中断。"""
    root = getattr(item, "root", item)
    kind = _value(getattr(root, "type", ""))
    if kind == TOOL_ITEM_TYPE:
        if not _bridge_resource_call(root):
            guard.classify(f"mcp__{getattr(root, 'server', '')}.{getattr(root, 'tool', '')}")
        return
    if kind and kind not in ALLOWED_ITEM_TYPES:
        raise ProviderError(
            ErrorCode.E_PROVIDER_REJECTED,
            "Codex 试图使用未开放的内置能力，已中断",
            provider="codex",
            item_type=kind,
        )


def _observe_notification(
    notif: Any,  # noqa: ANN401 - SDK 的 Notification
    observation: _CodexObservation,
    run: _CodexRun,
    capture: LoopCapture,
    dumped: list[Any],
) -> None:
    raw = notif.payload
    payload = dump_message(raw)
    method = getattr(notif, "method", None)
    if not str(method).lower().endswith("delta"):  # 流式增量不进转录：全文在 item/completed 里（一回合上百条）
        dumped.append({"method": method, "payload": payload})
    if method in ("item/started", "item/completed") and (started := getattr(raw, "item", None)) is not None:
        _check_item_allowed(started, run.guard)
        if _value(getattr(getattr(started, "root", started), "type", "")) in _RESPONSE_ITEM_TYPES:
            run.guard.require_tools()
    if method == "model/rerouted":
        run.use_model(getattr(raw, "to_model", None), run.provider)
    reported = getattr(raw, "token_usage", None)
    if reported is None and isinstance(payload, dict):
        reported = payload.get("token_usage")
    if reported is not None and (tokens := _tokens_of(reported)) is not None:
        observation.usage = reported
        capture.usage = _priced(tokens, run.spec)
        if tokens.total > run.tokens_seen:  # 累计值涨了 = 又完成了一次模型响应（重复推送的同一值不计）
            run.tokens_seen = tokens.total
            observation.responses += 1
            capture.requests += 1
            run.guard.require_tools()
            run.guard.check_steps(
                observation.responses, run.max_tool_calls, model=run.model or "codex", purpose=run.purpose
            )
    if method == "item/completed" and (item := getattr(raw, "item", None)) is not None:
        observation.items.append(item)
    if method == "turn/completed":
        observation.completed = getattr(raw, "turn", None)


def _stream_output(notif: Any, partials: dict[str, str], callback: Callable[[str], None] | None) -> None:
    if callback is None or notif.method != "item/agentMessage/delta":
        return
    item_id = str(getattr(notif.payload, "item_id", ""))
    delta = getattr(notif.payload, "delta", "")
    if isinstance(delta, str):
        partials[item_id] = partials.get(item_id, "") + delta
        callback(partials[item_id])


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


def _thread_config(bridge: McpBridge | None) -> dict[str, Any] | None:  # Codex 配置覆盖：开放的 JSON 形状
    """工具桥 → thread 级配置里的 stdio MCP 服务器（随 ``thread/start`` 经 JSON-RPC 交给 app-server）。"""
    if bridge is None:
        return None
    cmd = bridge.stdio_command()
    server = {
        "command": cmd.command,
        "args": list(cmd.args),
        "env": dict(cmd.env),
        "enabled": True,
        "enabled_tools": sorted(t.name for t in bridge.host.tools),
        "default_tools_approval_mode": "approve",
        "startup_timeout_sec": MCP_STARTUP_TIMEOUT,
        "tool_timeout_sec": client_tool_timeout_s(bridge.host.deps.config.tool_timeout_s),
    }
    return {"mcp_servers": {SERVER_NAME: server}}


async def probe_auth(gateway: Gateway, *, cli: CliRunner = run_cli) -> LoopStatus:
    """只探测 Codex 自己的登录；Fireside 的服务密钥仅供网关使用。"""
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
            detail="本机 Codex 尚未登录：在终端运行 codex login。",
        )
    said = (out.stdout + out.stderr).decode("utf-8", "replace")
    via = "ChatGPT 账号" if "ChatGPT" in said else "API 钥匙" if "API key" in said else "本机配置"
    return LoopStatus(installed=True, ready=True, auth="login", detail=f"使用本机 Codex 登录（{via}）。")


class CodexLoop:
    """``loops`` 注册表里的 ``codex`` 实现；``client_factory`` 供测试注入假客户端。"""

    name = "codex"
    tool_names = TOOL_NAMES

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

    async def _launch(self, scratch: str, *, with_tools: bool) -> CodexLaunch:
        """沿用 Codex 自己的登录，停用用户 MCP；临时目录与模型目录保持隔离。"""
        cwd = f"{scratch}/cwd"
        catalog_path = f"{scratch}/models.json"
        await asyncio.to_thread(_make_dirs, cwd, f"{scratch}/home")
        env: dict[str, str] = {}
        names = _mcp_names(await self._cli(env, cwd, ("mcp", "list", "--json")))
        if with_tools and SERVER_NAME in names:
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"本机 Codex 配置里已有叫 {SERVER_NAME} 的 MCP 服务器，请先将它改名。",
                provider="codex",
            )
        mcp = _mcp_overrides(names)
        catalog = _patched_catalog(await self._cli(env, cwd, ("debug", "models")))
        await asyncio.to_thread(_write_text, catalog_path, catalog)
        overrides = (*ISOLATION_OVERRIDES, *mcp, f"model_catalog_json={json.dumps(catalog_path)}")
        return CodexLaunch(env=env, cwd=cwd, overrides=overrides)

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        check_guards(request.purpose)
        model = model_for(request.ctx.model_override, "openai", "Codex")
        schema = _strict_schema(request.output_type.model_json_schema())
        host = ToolHost.for_request(request)
        guard = ToolGuard(
            self.tool_names,
            (t.name for t in host.tools),
            provider="codex",
            title="Codex",
            listed=host.listed if request.tools else None,
        )
        run = _CodexRun(self.gateway, guard, request.max_tool_calls, request.purpose)
        run.use_model(model, None)

        watch = Stopwatch()
        dumped: list[Any] = []
        outcome = "failed"
        output: OutT | None = None
        repaired = False
        result: _CodexTurn | None = None
        scratch: str = await asyncio.to_thread(_scratch_dir)
        try:
            async with contextlib.AsyncExitStack() as stack:  # 退出时先停 app-server，再关工具桥
                bridge = await stack.enter_async_context(McpBridge(host)) if request.tools else None
                launch = await self._launch(scratch, with_tools=bridge is not None)
                client = await stack.enter_async_context(self._client_factory(launch))
                request.deps.check_cancel()
                thread = await client.thread_start(
                    base_instructions=request.instructions,
                    cwd=launch.cwd,
                    model=model,
                    sandbox=_codex_sdk().Sandbox.read_only,
                    approval_mode=_codex_sdk().ApprovalMode.deny_all,
                    ephemeral=True,
                    config=_thread_config(bridge),
                )
                await self._read_model(thread, run)
                result = await self._turn(thread, request, schema, run, capture, dumped)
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
                        run,
                        capture,
                        dumped,
                        prompt=f"刚才的输出不合规：{exc}\n请只输出符合要求的 JSON 对象，不要包裹代码块。",
                    )
                    self._check_result(result, request.purpose)
                    try:
                        output = self._parse(result, request.output_type)
                    except (ValueError, PydanticValidationError) as exc2:
                        raise output_invalid("codex", run.model or "", request.purpose, [str(exc), str(exc2)]) from exc2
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
            used = run.model or "codex"
            observed_usage = capture.usage
            if observed_usage is not None:
                capture.usage = replace(
                    observed_usage,
                    model=used,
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
                model=used,
                outcome=outcome,
                usage=capture.usage,
            )
        if output is None:  # pragma: no cover - 成功路径必有输出；失败路径上面已经抛出
            raise RuntimeError(f"loop {self.name} finished without output")
        return LoopResult(
            output=output, requests=capture.requests, usage=capture.usage, messages_json=capture.messages_json
        )

    # ------------------------------------------------------------ 回合
    async def _read_model(self, thread: Any, run: _CodexRun) -> None:  # noqa: ANN401 - SDK 的 AsyncThread
        """Codex 实际用的模型（没指定时由它自选）；读不到就按指定的记。"""
        try:
            info = await thread.read()
        except Exception:  # noqa: BLE001 - 只为记账，读不到不影响回合
            logger.debug("could not read the codex thread", exc_info=True)
            return
        started = getattr(info, "thread", None)
        run.use_model(getattr(started, "model", None), getattr(started, "model_provider", None))

    async def _turn(
        self,
        thread: Any,  # noqa: ANN401 - SDK 的 AsyncThread
        request: LoopRequest[Any],
        schema: dict[str, Any],
        run: _CodexRun,
        capture: LoopCapture,
        dumped: list[Any],
        *,
        prompt: str | None = None,
    ) -> _CodexTurn:
        """跑一个 turn：单次消费公开通知流，同时做取消、转录、用量与结果收集。"""
        request.deps.check_cancel()
        handle = await thread.turn(prompt if prompt is not None else request.prompt, output_schema=schema)
        stream: AsyncIterator[Any] = handle.stream()
        observation = _CodexObservation()
        partials: dict[str, str] = {}
        try:
            async for notif in stream:
                request.deps.check_cancel()
                _observe_notification(notif, observation, run, capture, dumped)
                _stream_output(notif, partials, request.on_output)
            request.deps.check_cancel()  # 桥上工具与通知流并行：宿主可能在流结束后才记下 fatal
        except BaseException:
            interrupt = getattr(handle, "interrupt", None)
            if interrupt is not None:
                try:
                    await interrupt()
                except Exception:  # noqa: BLE001 - 中断失败不掩盖原始异常
                    logger.warning("codex interrupt failed", exc_info=True)
            raise
        finally:
            if observation.responses == 0:  # 没报用量的 turn 也至少发过一次请求
                capture.requests += 1
        completed = observation.completed
        if completed is None:
            raise RuntimeError("codex turn completed event not received")
        items = observation.items
        if not items:
            items = list(getattr(completed, "items", ()) or ())
            for item in items:
                _check_item_allowed(item, run.guard)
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


__all__ = [
    "ALLOWED_ITEM_TYPES",
    "CATALOG_PATCH",
    "ISOLATION_OVERRIDES",
    "RESOURCE_TOOLS",
    "TOOL_ITEM_TYPE",
    "TOOL_NAMES",
    "CodexLaunch",
    "CodexLoop",
    "probe_auth",
]
