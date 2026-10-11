"""工具目录（20-agents.md §4）。全部只读、全部 ``async``（pydantic-ai 不允许在同步工具里再起同步运行）。

每个工具调用都会：先过取消检查 → 超出每回合上限时不执行、请实例直接行动 → 执行 → 记一条 ``ToolCallRecord``。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from fireside_llm import CallContext
from pydantic_ai import RunContext, Tool

from fireside_agents.config import AgentsConfig
from fireside_agents.model import TOOL_PERSPECTIVE, AgentProfile, ToolCallRecord, TraceContext
from fireside_agents.monologue import InnerContext, InnerVoice
from fireside_agents.ports import AuthorLens, SeatLens

logger = logging.getLogger(__name__)

ENOUGH = "（你已经想得够多了，现在就行动吧。）"


@dataclass
class TurnDeps:
    """一次实例调用的依赖与收集器（每次调用新建，调用结束即丢弃：INV-2）。"""

    profile: AgentProfile
    ctx: CallContext
    config: AgentsConfig
    seat_lens: SeatLens | None = None
    author_lens: AuthorLens | None = None
    inner_voice: InnerVoice | None = None
    inner_context: InnerContext | None = None
    context: TraceContext | None = None  # 这次调用所用的上下文构建记录（未传入 = 不记录）
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    inner_monologues: list[str] = field(default_factory=list)
    dry_run: bool = False

    def check_cancel(self) -> None:
        if self.ctx.cancel_check is not None:
            self.ctx.cancel_check()


def _preview(value: str | list[str], n: int) -> str:
    text = "\n".join(value) if isinstance(value, list) else value
    return text if len(text) <= n else text[: n - 1] + "…"


async def _traced[R: (str, list[str])](
    deps: TurnDeps, name: str, args: dict[str, str], fn: Callable[[], Awaitable[R]]
) -> R | str:
    """执行一个工具并记一条 ``ToolCallRecord``；超出每回合上限时不执行，返回 ``ENOUGH``。"""
    deps.check_cancel()
    if len(deps.tool_calls) >= deps.profile.max_tool_calls:
        logger.info("tool %s skipped: per-turn limit %d reached", name, deps.profile.max_tool_calls)
        deps.tool_calls.append(ToolCallRecord(name=name, args=args, result_preview=ENOUGH, error="limit"))
        return ENOUGH
    t0 = time.monotonic()
    try:
        result = await fn()
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        deps.tool_calls.append(ToolCallRecord(name=name, args=args, ms=ms, error=f"{type(exc).__name__}: {exc}"))
        logger.warning("tool %s failed seat=%s: %s", name, deps.ctx.seat_id, exc)
        raise
    ms = int((time.monotonic() - t0) * 1000)
    deps.tool_calls.append(
        ToolCallRecord(
            name=name, args=args, ms=ms, result_preview=_preview(result, deps.config.tool_result_preview_chars)
        )
    )
    logger.debug("tool %s ok seat=%s ms=%d", name, deps.ctx.seat_id, ms)
    return result


# ---------------------------------------------------------------- 角色视角
async def inner_monologue(ctx: RunContext[TurnDeps], about: str) -> str:
    """在心里想一想——只有你自己知道，别人听不见也看不见。about：想什么（一个人、一句话、一件事）。返回你此刻的念头。"""
    deps = ctx.deps

    async def run() -> str:
        if deps.inner_voice is None or deps.inner_context is None:
            return "（此刻脑子里一片空白。）"
        text = await deps.inner_voice.aspeak(deps.profile, deps.inner_context, about, deps.ctx)
        deps.inner_monologues.append(text)
        return text

    return await _traced(deps, "inner_monologue", {"about": about}, run)


async def recall(ctx: RunContext[TurnDeps], query: str) -> list[str] | str:
    """检索你可见的历史片段中与 query 有关的原文；台词是人物当时的说法，不等于已核实的事实。"""
    deps = ctx.deps

    async def run() -> list[str]:
        if deps.seat_lens is None:
            return []
        return await deps.seat_lens.recall(query, deps.config.recall_limit)

    return await _traced(deps, "recall", {"query": query}, run)


async def what_i_know_about(ctx: RunContext[TurnDeps], name: str) -> list[str] | str:
    """你知道的、与某个人 / 地方 / 东西有关的事。name：名字。"""
    deps = ctx.deps

    async def run() -> list[str]:
        if deps.seat_lens is None:
            return []
        return await deps.seat_lens.known_about(name, deps.config.known_limit)

    return await _traced(deps, "what_i_know_about", {"name": name}, run)


async def look_around(ctx: RunContext[TurnDeps]) -> str:
    """查看当前交流范围与本幕登记的参与角色；不判断人物位置或谁能听见。"""
    deps = ctx.deps

    async def run() -> str:
        return await deps.seat_lens.surroundings() if deps.seat_lens is not None else ""

    return await _traced(deps, "look_around", {}, run)


# ---------------------------------------------------------------- 作者视角
async def seat_profile(ctx: RunContext[TurnDeps], name: str) -> str:
    """查看某个角色的档案（含只给驱动席看的扮演备注）。name：角色名。"""
    deps = ctx.deps

    async def run() -> str:
        return await deps.author_lens.seat_profile(name) if deps.author_lens is not None else ""

    return await _traced(deps, "seat_profile", {"name": name}, run)


async def search_facts(ctx: RunContext[TurnDeps], query: str) -> list[str] | str:
    """在此刻作数的设定里查找与 query 有关的条目（返回 [设定 id] 陈述）。"""
    deps = ctx.deps

    async def run() -> list[str]:
        if deps.author_lens is None:
            return []
        return await deps.author_lens.search_facts(query, deps.config.known_limit)

    return await _traced(deps, "search_facts", {"query": query}, run)


#: 工具名 → 工具函数（参数各不相同，故 ``Callable[..., ...]``；返回文本或若干行文本）。
REGISTRY: dict[str, Callable[..., Awaitable[str | list[str]]]] = {
    "inner_monologue": inner_monologue,
    "recall": recall,
    "what_i_know_about": what_i_know_about,
    "look_around": look_around,
    "seat_profile": seat_profile,
    "search_facts": search_facts,
}
if set(REGISTRY) != set(TOOL_PERSPECTIVE):  # pragma: no cover - 导入期自检
    raise RuntimeError("工具目录与视角表不一致")


def build_tools(names: tuple[str, ...]) -> list[Tool[TurnDeps]]:
    return [Tool(REGISTRY[n], takes_ctx=True, name=n, max_retries=1) for n in names if n in REGISTRY]


__all__ = ["ENOUGH", "REGISTRY", "TurnDeps", "build_tools"]
