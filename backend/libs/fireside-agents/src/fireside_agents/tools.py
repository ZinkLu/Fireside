"""工具目录（20-agents.md §4）。全部只读、全部 ``async``，harness 无关。

每个工具是一个 ``LoopTool``：``async (deps: TurnDeps, 参数…) -> 文本`` 的目录项。所有引擎都经同一个工具宿主
执行它：pydantic-ai 同进程直连（``loops.pydantic_ai.bind_tools``），外部引擎经 MCP 工具桥（``loops._mcp_bridge``）。

工具函数只做业务：不数上限、不查取消、不写调用记录——这些都在工具宿主（``tool_host.ToolHost``，
22-tool-layer.md §3.2）里只实现一次。
"""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from fireside_llm import CallContext

from fireside_agents.config import AgentsConfig
from fireside_agents.drafts import TurnDrafter
from fireside_agents.loop import LoopTool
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
    drafter: TurnDrafter | None = None  # 演员回合的实时草稿（D-070）；None = 不流式
    dry_run: bool = False
    #: 需要中止本次 run 的原异常（工具宿主在 §3.5 的中止路径上设置）；下一个检查点原样上抛。
    fatal: BaseException | None = None

    def check_cancel(self) -> None:
        if self.fatal is not None:
            raise self.fatal
        if self.ctx.cancel_check is not None:
            self.ctx.cancel_check()


# ---------------------------------------------------------------- 角色视角
async def inner_monologue(deps: TurnDeps, about: str) -> str:
    """在心里想一想——只有你自己知道，别人听不见也看不见。about：想什么（一个人、一句话、一件事）。返回你此刻的念头。"""
    if deps.inner_voice is None or deps.inner_context is None:
        return "（此刻脑子里一片空白。）"
    drafter = deps.drafter
    text = await deps.inner_voice.aspeak(
        deps.profile, deps.inner_context, about, deps.ctx, on_output=drafter.thought if drafter else None
    )
    deps.inner_monologues.append(text)
    if drafter is not None:
        drafter.thought_done(text)
    return text


async def recall(deps: TurnDeps, query: str) -> list[str]:
    """检索你可见的历史片段中与 query 有关的原文；台词是人物当时的说法，不等于已核实的事实。"""
    if deps.seat_lens is None:
        return []
    return await deps.seat_lens.recall(query, deps.config.recall_limit)


async def what_i_know_about(deps: TurnDeps, name: str) -> list[str]:
    """你知道的、与某个人 / 地方 / 东西有关的事。name：名字。"""
    if deps.seat_lens is None:
        return []
    return await deps.seat_lens.known_about(name, deps.config.known_limit)


async def look_around(deps: TurnDeps) -> str:
    """查看当前交流范围与本幕登记的参与角色；不判断人物位置或谁能听见。"""
    return await deps.seat_lens.surroundings() if deps.seat_lens is not None else ""


# ---------------------------------------------------------------- 作者视角
async def seat_profile(deps: TurnDeps, name: str) -> str:
    """查看某个角色的档案（含只给驱动席看的扮演备注）。name：角色名。"""
    return await deps.author_lens.seat_profile(name) if deps.author_lens is not None else ""


async def search_facts(deps: TurnDeps, query: str) -> list[str]:
    """在此刻作数的设定里查找与 query 有关的条目（返回 [设定 id] 陈述）。"""
    if deps.author_lens is None:
        return []
    return await deps.author_lens.search_facts(query, deps.config.known_limit)


#: 工具名 → 工具函数（首参 ``TurnDeps``，其余参数各不相同，故 ``Callable[..., ...]``）。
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


# ---------------------------------------------------------------- 中立目录
_SCALAR_JSON: Mapping[object, str] = {str: "string", int: "integer", float: "number", bool: "boolean"}

#: 工具名规则（22-tool-layer.md §3.1）：加上 ``mcp__fireside__`` 前缀仍在各家 64 字符的上限内。
TOOL_NAME_RULE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def _parameters(fn: Callable[..., Awaitable[str | list[str]]]) -> dict[str, Any]:
    """从工具函数签名推参数 JSON Schema。目录里的参数都是简单标量；更复杂的形状需显式构造 ``LoopTool``。"""
    props: dict[str, Any] = {}
    required: list[str] = []
    for p in list(inspect.signature(fn, eval_str=True).parameters.values())[1:]:  # 跳过 deps
        kind = _SCALAR_JSON.get(p.annotation)
        if kind is None:
            raise RuntimeError(
                f"工具 {fn.__name__} 的参数 {p.name}（{p.annotation!r}）没有对应的 JSON Schema"
            )  # pragma: no cover - 导入期自检
        props[p.name] = {"type": kind}
        if p.default is inspect.Parameter.empty:
            required.append(p.name)
    schema: dict[str, Any] = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


#: 工具名 → 中立工具（名字、描述、参数 schema、函数）。描述取函数 docstring，单一事实来源。
def define_tool(fn: Callable[..., Awaitable[str | list[str]]], *, status: str | None = None) -> LoopTool:
    """从同一份函数定义生成中立工具，供演出和创作工具共用所有 harness 的适配器。

    ``status``：调用开始时给界面的状态文字（由工具宿主发出）。名字不合规在定义期就拒绝（AC-TOOL-11）。
    """
    if TOOL_NAME_RULE.fullmatch(fn.__name__) is None:
        raise RuntimeError(f"工具名不合规：{fn.__name__}（需要 {TOOL_NAME_RULE.pattern}）")
    return LoopTool(
        name=fn.__name__,
        description=(inspect.getdoc(fn) or "").strip(),
        parameters=_parameters(fn),
        func=fn,
        status=status,
    )


TOOL_LIBRARY: Mapping[str, LoopTool] = {name: define_tool(fn) for name, fn in REGISTRY.items()}


def check_tool_names(names: Iterable[str]) -> tuple[str, ...]:
    """别处定义的一组工具名的导入期自检（22-tool-layer §3.1，AC-TOOL-11）：合规、彼此不重名、不与角色工具重名。

    角色工具自己在 ``define_tool`` 里查合规（``TOOL_LIBRARY`` 导入即生成），按名字登记故不会重名；
    创作工具等在实例上现场生成目录的，在定义模块里调用本函数。返回名字元组。
    """
    out = tuple(names)
    bad = [n for n in out if TOOL_NAME_RULE.fullmatch(n) is None]
    clash = sorted({n for n in out if out.count(n) > 1} | (set(out) & set(TOOL_LIBRARY)))
    if bad or clash:
        raise RuntimeError(f"工具名不合规或重名：不合规 {bad}，重名 {clash}（规则 {TOOL_NAME_RULE.pattern}）")
    return out


def build_loop_tools(names: tuple[str, ...]) -> tuple[LoopTool, ...]:
    """按名字取中立工具（未知名字跳过；名字集合在档案 / 模板校验时已保证已知）。"""
    return tuple(TOOL_LIBRARY[n] for n in names if n in TOOL_LIBRARY)


__all__ = [
    "ENOUGH",
    "REGISTRY",
    "TOOL_LIBRARY",
    "TOOL_NAME_RULE",
    "TurnDeps",
    "build_loop_tools",
    "check_tool_names",
    "define_tool",
]
