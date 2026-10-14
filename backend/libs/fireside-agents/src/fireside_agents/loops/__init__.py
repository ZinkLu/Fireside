"""loop 注册表（20-agents.md §3.2）：harness 是可替换的第二公民，这里登记都有谁。

加一个新的 harness：

1. 实现中立契约 ``loop.AgentLoop``（一个模块放一个实现，SDK 延迟 import）；
2. 在 ``model.LoopName`` 里补名字，在 ``_MAKERS`` 登记构造，在 ``KNOWN_LOOPS`` 补一条说明；
3. 有额外依赖就加一个 optional dependency（``fireside-agents[<name>]``），``LoopInfo.extra`` 写明，
   ``_EXTRA_MODULES`` 补上它的顶层模块；驱动本机命令行的（Kimi Code、OpenCode）在 ``LoopInfo.command`` 写命令名
   与缺省安装位置。

选择优先级：角色模板 ``AgentTemplate.loop`` → 全局配置 ``agents.loop``（缺省 ``pydantic_ai``；设置页存过的
全局引擎在启动时覆盖它）；测试与组合根可用 ``AgentHost(loop=…)`` 整个替换。未安装可选依赖时选择该 loop
会被明确拒绝，找不到本机命令行同样拒绝（``missing_requirement``）。``probe_loop`` 给设置页报「能不能跑」：
内置看文本服务，SDK 实现看可选依赖与本机登录 / 钥匙，命令行实现看版本与本机登录 / 存的密钥。
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from fireside_kernel.errors import ValidationError
from fireside_llm import Gateway

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import AgentLoop, LoopName
from fireside_agents.loops._shared import LoopAuth, LoopStatus, find_cli

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoopInfo:
    """注册表里的一项：设置页展示「都有哪些 harness、能不能用」。"""

    name: str
    title: str  # 界面显示名
    description: str  # 界面说明（用户可见，避开 06-glossary §7 禁用词）
    extra: str | None  # 需要的可选依赖（None = 内置，装了就有）
    module: str  # 实现模块（可用性探测用）
    #: 不经网关的 harness（自带运行时与登录）：目录里查不到所用模型、或没配模型由运行时自选时，
    #: 上下文预算按这个窗口算；None = 经网关调用，预算与实际调用同一解析（``AgentHost.context_model``）
    context_window: int | None = None
    #: 驱动的本机命令行（None = 不需要）；找不到时不可选。``command_paths`` 是 PATH 之外的缺省安装位置
    command: str | None = None
    command_paths: tuple[str, ...] = ()
    #: 模型 id 的前缀与写法（``<前缀>:<名字>``）。``model_namespace`` 只给自己解析模型名、网关目录里没有的
    #: harness（目录据此放行这类 id）；``model_format`` 是设置页上的写法提示
    model_namespace: str | None = None
    model_format: str | None = None
    #: 命名空间里的模型在 models.dev 的提供方 id：目录据此给出价格与窗口，harness 按它估算费用
    model_source: str | None = None


#: 名字 → 元数据。内置实现随包发布；SDK 实现按需安装（uv sync --extra claude / --extra codex / --extra antigravity）；
#: 命令行实现只要本机装了对应的工具（Kimi Code / OpenCode 2.x）。
KNOWN_LOOPS: Mapping[str, LoopInfo] = {
    "pydantic_ai": LoopInfo(
        name="pydantic_ai",
        title="pydantic-ai（内置）",
        description="经文本服务调用，用量统一记账；支持技能、工具结果另存与自动压缩。",
        extra=None,
        module="fireside_agents.loops.pydantic_ai",
    ),
    "claude_sdk": LoopInfo(
        name="claude_sdk",
        title="Claude Agent SDK",
        description="经本机 Claude Code 运行，角色工具照常可用；用本机登录或 Anthropic API 密钥。",
        extra="fireside-agents[claude]",
        module="fireside_agents.loops.claude_sdk",
        context_window=200_000,
        model_format="anthropic:<模型名>",
    ),
    "codex": LoopInfo(
        name="codex",
        title="Codex",
        description="经本机 Codex 运行，用本机登录或 OpenAI API 密钥；与本机的其他 Codex 配置隔离，角色工具照常可用。",
        extra="fireside-agents[codex]",
        module="fireside_agents.loops.codex",
        context_window=272_000,  # codex debug models：当前各型号的输入窗口
        model_format="openai:<模型名>",
    ),
    "kimi_code": LoopInfo(
        name="kimi_code",
        title="Kimi Code",
        description="经本机 Kimi Code 运行，用它的登录与默认配置；与本机的其他 Kimi 配置隔离，角色工具照常可用。",
        extra=None,
        module="fireside_agents.loops.kimi_code",
        context_window=262_144,  # Kimi Code 各型号的最小输入窗口（256k）
        command="kimi",
        command_paths=("~/.kimi-code/bin/kimi",),
        model_namespace="kimi",
        model_format="kimi:<Kimi Code 里的模型别名>，如 kimi:kimi-code/k3",
    ),
    "opencode": LoopInfo(
        name="opencode",
        title="OpenCode",
        description="经本机 OpenCode 2.x 运行，用它存的 API 密钥；与本机的其他 OpenCode 配置隔离，角色工具照常可用。",
        extra=None,
        module="fireside_agents.loops.opencode",
        context_window=128_000,  # 模型由 OpenCode 自选时按常见的较小窗口估
        command="opencode",
        command_paths=("~/.opencode/bin/opencode",),
        model_namespace="opencode",
        model_format="opencode:<提供方>/<模型>，如 opencode:deepseek/deepseek-v4-pro",
    ),
    "antigravity": LoopInfo(
        name="antigravity",
        title="Antigravity",
        description=("经 Antigravity SDK 运行，用 Gemini API 密钥；与本机的 Antigravity 配置隔离，角色工具照常可用。"),
        extra="fireside-agents[antigravity]",
        module="fireside_agents.loops.antigravity",
        context_window=1_048_576,  # Gemini 3.x 各型号的输入窗口（1M）
        model_namespace="google",
        model_source="google",
        model_format="google:<模型名>，如 google:gemini-3.8-flash",
    ),
}

type _Maker = Callable[[Gateway, AgentsConfig, Sequence[Path]], AgentLoop]


# 各实现的构造（延迟 import：注册表本身不依赖任何具体 harness）
def _make_pydantic_ai(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
    from fireside_agents.loops.pydantic_ai import PydanticAiLoop

    return PydanticAiLoop(gateway, config=config, skill_roots=skill_roots)


def _make_claude_sdk(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
    from fireside_agents.loops.claude_sdk import ClaudeSdkLoop

    return ClaudeSdkLoop(gateway, config=config)


def _make_codex(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
    from fireside_agents.loops.codex import CodexLoop

    return CodexLoop(gateway, config=config)


def _make_kimi_code(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
    from fireside_agents.loops.kimi_code import KimiCodeLoop

    return KimiCodeLoop(gateway, config=config)


def _make_opencode(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
    from fireside_agents.loops.opencode import OpenCodeLoop

    return OpenCodeLoop(gateway, config=config)


def _make_antigravity(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
    from fireside_agents.loops.antigravity import AntigravityLoop

    return AntigravityLoop(gateway, config=config)


#: 名字 → 构造。
_MAKERS: Mapping[str, _Maker] = {
    "pydantic_ai": _make_pydantic_ai,
    "claude_sdk": _make_claude_sdk,
    "codex": _make_codex,
    "kimi_code": _make_kimi_code,
    "opencode": _make_opencode,
    "antigravity": _make_antigravity,
}

#: SDK 实现 → 它的顶层模块（判断可选依赖装没装，只找不 import）。
_EXTRA_MODULES: Mapping[str, str] = {
    "claude_sdk": "claude_agent_sdk",
    "codex": "openai_codex",
    "antigravity": "google.antigravity",
}


def loop_available(name: str) -> bool:
    """这个 harness 现在能不能用：内置恒真；SDK 实现 = 可选依赖已安装；命令行实现 = 找得到命令行。只探测，不 import。"""
    return KNOWN_LOOPS.get(name) is not None and missing_requirement(name) is None


def missing_requirement(name: str) -> str | None:
    """不能用的原因（界面与报错文案）；能用 → None。"""
    info = KNOWN_LOOPS[name]
    if info.extra is not None and not _extra_installed(name):
        return f"需要先安装可选依赖 {info.extra}"
    if info.command is not None and find_cli(info.command, info.command_paths) is None:
        return f"找不到本机的 {info.command} 命令行：先安装 {info.title}"
    return None


def _extra_installed(name: str) -> bool:
    top_level = _EXTRA_MODULES.get(name)
    if top_level is None:
        return True
    try:
        return importlib.util.find_spec(top_level) is not None
    except ImportError:  # 残缺安装，或 google 命名空间包都不在
        return False


async def probe_loop(name: str, gateway: Gateway) -> LoopStatus:
    """这个 harness 此刻能不能跑（设置页）。只读探测：不发模型请求，不回传账号信息。"""
    info = KNOWN_LOOPS.get(name)
    if info is None:
        raise ValidationError("未知的 agent loop harness", {"loop": name, "allowed": sorted(KNOWN_LOOPS)})
    if (missing := missing_requirement(name)) is not None:
        return LoopStatus(installed=False, ready=False, detail=f"{missing}。")
    if name == "claude_sdk":
        from fireside_agents.loops.claude_sdk import probe_auth

        return await probe_auth(gateway)
    if name == "codex":
        from fireside_agents.loops.codex import probe_auth

        return await probe_auth(gateway)
    if name == "kimi_code":
        from fireside_agents.loops.kimi_code import probe_auth

        return await probe_auth(gateway)
    if name == "opencode":
        from fireside_agents.loops.opencode import probe_auth

        return await probe_auth(gateway)
    if name == "antigravity":
        from fireside_agents.loops.antigravity import probe_auth

        return await probe_auth(gateway)
    router = gateway.router
    model = router.policy.force_model or router.effective_defaults().default
    if model:
        return LoopStatus(installed=True, ready=True, auth="gateway", detail=f"经文本服务调用，当前使用 {model}。")
    return LoopStatus(
        installed=True, ready=False, auth="gateway", detail="还没有可用的文本服务：配置 API 密钥或添加本地服务。"
    )


def build_loop(
    name: str, *, gateway: Gateway, config: AgentsConfig | None = None, skill_roots: Sequence[Path] = ()
) -> AgentLoop:
    """按名字构造 harness。未知名字、或可选依赖未安装，都在这里拒绝（不带病运行）。"""
    if name not in KNOWN_LOOPS:
        raise ValidationError("未知的 agent loop harness", {"loop": name, "allowed": sorted(KNOWN_LOOPS)})
    if (missing := missing_requirement(name)) is not None:
        info = KNOWN_LOOPS[name]
        raise ValidationError(
            f"这个运行引擎用不了：{missing}",
            {"loop": name, "extra": info.extra, "command": info.command},
        )
    loop = _MAKERS[name](gateway, config or AgentsConfig(), skill_roots)
    logger.debug("agent loop constructed: %s", loop.name)
    return loop


if not set(get_args(LoopName)) == set(KNOWN_LOOPS) == set(_MAKERS):  # pragma: no cover - 导入期自检
    raise RuntimeError("LoopName 与 loop 注册表不一致")


__all__ = [
    "KNOWN_LOOPS",
    "LoopAuth",
    "LoopInfo",
    "LoopStatus",
    "build_loop",
    "loop_available",
    "missing_requirement",
    "probe_loop",
]
