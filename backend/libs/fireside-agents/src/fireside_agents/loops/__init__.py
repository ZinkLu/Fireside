"""loop 注册表（20-agents.md §3.2）：harness 是可替换的第二公民，这里登记都有谁。

加一个新的 harness：

1. 实现中立契约 ``loop.AgentLoop``（一个模块放一个实现，SDK 延迟 import）；
2. 在 ``model.LoopName`` 里补名字，在 ``_FACTORIES`` 登记构造，在 ``KNOWN_LOOPS`` 补一条说明；
3. 有额外依赖就加一个 optional dependency（``fireside-agents[<name>]``），``LoopInfo.extra`` 写明。

选择优先级：角色模板 ``AgentTemplate.loop`` → 全局配置 ``agents.loop``（缺省 ``pydantic_ai``；设置页存过的
全局引擎在启动时覆盖它）；测试与组合根可用 ``AgentHost(loop=…)`` 整个替换。未安装可选依赖时选择该 loop
会被明确拒绝。``probe_loop`` 给设置页报「能不能跑」：内置看文本服务，SDK 实现看可选依赖与本机登录 / 钥匙。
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
from fireside_agents.loops._shared import LoopAuth, LoopStatus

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


#: 名字 → 元数据。内置实现随包发布；SDK 实现按需安装（uv sync --extra claude / --extra codex）。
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
    ),
    "codex": LoopInfo(
        name="codex",
        title="Codex",
        description="经本机 Codex 运行，与本机的其他 Codex 配置隔离；暂不支持角色工具（演员不能回想与独白）。",
        extra="fireside-agents[codex]",
        module="fireside_agents.loops.codex",
        context_window=272_000,  # codex debug models：当前各型号的输入窗口
    ),
}

#: 名字 → 构造（延迟 import：注册表本身不依赖任何具体 harness）。
_FACTORIES: dict[str, Callable[[Gateway, AgentsConfig, Sequence[Path]], AgentLoop]] = {}


def _factory(name: str) -> Callable[[Gateway, AgentsConfig, Sequence[Path]], AgentLoop]:
    if name not in _FACTORIES:
        if name == "pydantic_ai":
            from fireside_agents.loops.pydantic_ai import PydanticAiLoop

            def make(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
                return PydanticAiLoop(gateway, config=config, skill_roots=skill_roots)

        elif name == "claude_sdk":
            from fireside_agents.loops.claude_sdk import ClaudeSdkLoop

            def make(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
                return ClaudeSdkLoop(gateway, config=config)

        elif name == "codex":
            from fireside_agents.loops.codex import CodexLoop

            def make(gateway: Gateway, config: AgentsConfig, skill_roots: Sequence[Path]) -> AgentLoop:
                return CodexLoop(gateway, config=config)

        else:
            raise ValidationError("未知的 agent loop harness", {"loop": name, "allowed": sorted(KNOWN_LOOPS)})
        _FACTORIES[name] = make
    return _FACTORIES[name]


def loop_available(name: str) -> bool:
    """这个 harness 现在能不能用（内置恒真；SDK 实现 = 可选依赖已安装）。只探测，不 import。"""
    info = KNOWN_LOOPS.get(name)
    if info is None:
        return False
    if info.extra is None:
        return True
    top_level = {"claude_sdk": "claude_agent_sdk", "codex": "openai_codex"}.get(name)
    if top_level is None:
        return True
    try:
        return importlib.util.find_spec(top_level) is not None
    except ImportError:  # pragma: no cover - 残缺安装
        return False


async def probe_loop(name: str, gateway: Gateway) -> LoopStatus:
    """这个 harness 此刻能不能跑（设置页）。只读探测：不发模型请求，不回传账号信息。"""
    info = KNOWN_LOOPS.get(name)
    if info is None:
        raise ValidationError("未知的 agent loop harness", {"loop": name, "allowed": sorted(KNOWN_LOOPS)})
    if not loop_available(name):
        return LoopStatus(installed=False, ready=False, detail=f"需要先安装可选依赖 {info.extra}。")
    if name == "claude_sdk":
        from fireside_agents.loops.claude_sdk import probe_auth

        return await probe_auth(gateway)
    if name == "codex":
        from fireside_agents.loops.codex import probe_auth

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
    if not loop_available(name):
        info = KNOWN_LOOPS[name]
        raise ValidationError(
            f"这个运行引擎需要先安装可选依赖 {info.extra}",
            {"loop": name, "extra": info.extra},
        )
    loop = _factory(name)(gateway, config or AgentsConfig(), skill_roots)
    logger.debug("agent loop constructed: %s", loop.name)
    return loop


if set(get_args(LoopName)) != set(KNOWN_LOOPS):  # pragma: no cover - 导入期自检
    raise RuntimeError("LoopName 与 loop 注册表不一致")


__all__ = [
    "KNOWN_LOOPS",
    "LoopAuth",
    "LoopInfo",
    "LoopStatus",
    "build_loop",
    "loop_available",
    "probe_loop",
]
