"""agent loop 的中立契约（20-agents.md §3.2）：harness 是可替换的第二公民。

实例（``roles.py``）只面对这里的 ``AgentLoop``：给一次调用的全部输入（提示词、最终系统指令、
工具目录、输出类型、依赖），拿回结构化输出、用量与转录。真正跑工具循环的东西——内置缺省的
pydantic-ai、Claude Agent SDK、Codex、经 ACP 驱动的 Kimi Code 与 OpenCode——实现同一个协议，由 ``loops`` 注册表按名字构造
（角色模板 ``loop`` → 全局 ``agents.loop``），组合时换掉即可。

本文件不 import pydantic-ai：

- 工具是 ``LoopTool``（名字、描述、参数 JSON Schema、``async (deps, 参数…)`` 的函数），
  各 harness 接入同一个工具宿主（pydantic-ai 直连成 ``Tool``，外部引擎经 MCP 工具桥）；
- 转录是 ``messages_json`` 字符串，格式归 harness 所有（pydantic-ai 是 ModelMessagesTypeAdapter
  的 JSON；别的 harness 用自己的），trace 只存不解析；
- 计量（一次 loop = 账本一条，INV-9）由 harness 自己负责：内置实现走 ``Gateway.metered``，
  SDK 实现走 ``loops._shared.record_usage``（自己的账本路径，同一套归因规则）。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic, Protocol, TypeAlias, TypeVar

from fireside_llm import CallContext, Usage
from pydantic import BaseModel

from fireside_agents.model import HarnessSettings, LoopName

if TYPE_CHECKING:
    from fireside_agents.tools import TurnDeps

OutT = TypeVar("OutT", bound=BaseModel)

#: 中立工具函数：首参是依赖，其余参数与 ``LoopTool.parameters`` 一一对应；返回文本或若干行文本。
ToolFunc: TypeAlias = Callable[..., Awaitable[str | list[str]]]


@dataclass(frozen=True)
class LoopTool:
    """工具目录里的一项（harness 无关）。"""

    name: str
    description: str
    parameters: Mapping[str, Any]  # 参数 JSON Schema（开放形状：工具参数的原样描述）
    func: ToolFunc
    status: str | None = None  # 调用开始时给界面的状态文字（由工具宿主发出）


@dataclass(frozen=True)
class LoopRequest(Generic[OutT]):
    """一次 loop 调用的全部输入。

    ``ctx`` 是这次调用生效的上下文（模型覆盖已按模板 ⊕ 档案解析，取消检查也在这里）；
    ``deps`` 是工具与收集器用的依赖，``deps.ctx`` 保持调用方传入的原样。
    """

    purpose: str  # 记账用途（如 actor_turn）
    name: str  # 这次调用的名字（日志与 harness 自己的命名）
    prompt: str
    instructions: str  # 最终系统指令（基础 → 模板 → 档案，已组装）
    output_type: type[OutT]
    tools: tuple[LoopTool, ...]
    harness: HarnessSettings  # 能力开关；各 harness 自行取用，不认识的项忽略
    ctx: CallContext
    deps: TurnDeps
    max_tool_calls: int
    max_tokens: int | None = None
    # 当前模型响应的累计结构化输出；不包含 thinking。回调只观察，不能写入领域状态。
    on_output: Callable[[str], None] | None = None
    # 工具调用开始时的状态文字（工具声明了 status 才发，由工具宿主发出）；供创作助手展示进度。
    on_tool_status: Callable[[str], None] | None = None


@dataclass(frozen=True)
class LoopResult(Generic[OutT]):
    """成功路径的返回：结构化输出 + loop 层的观察值。"""

    output: OutT
    requests: int  # 模型响应数（工具循环里的多次请求合在一起）
    usage: Usage | None
    messages_json: str | None  # harness 自己的转录格式


@dataclass
class LoopCapture:
    """失败路径的部分观察：trace 成败都写（20-agents.md §3），所以 harness 抛出前要尽量填上。"""

    requests: int = 0
    usage: Usage | None = None
    messages_json: str | None = None


class ToolNames(Protocol):
    """引擎的工具名映射（22-tool-layer §3.4）：规范名 ↔ 模型看到的名字。

    ``canonical`` 只负责解析名字形状（前缀是不是这台引擎的 Fireside 工具）；
    「在不在本回合目录」由调用方（越界守卫）判定。
    """

    def visible(self, name: str) -> str:
        """规范名 → 模型看到的名字（提示词里提到工具名时用它渲染，不写死规范名）。"""
        ...

    def canonical(self, reported: str) -> str | None:
        """引擎报上来的名字 → 规范名；不是这台引擎的 Fireside 工具 → None。"""
        ...


@dataclass(frozen=True)
class PrefixedToolNames:
    """带前缀的映射：模型看到 ``<前缀><规范名>``（如 ``mcp__fireside__recall``、``fireside_recall``）。

    空前缀（内置 pydantic-ai 直连）：模型看到的就是规范名。
    """

    prefix: str = ""

    def visible(self, name: str) -> str:
        return f"{self.prefix}{name}"

    def canonical(self, reported: str) -> str | None:
        if self.prefix and not reported.startswith(self.prefix):
            return None
        return reported.removeprefix(self.prefix)


class AgentLoop(Protocol):
    """跑一次工具循环：结构化输出进，结构化输出出。

    实现约定：

    - 成功返回 ``LoopResult``，并把同一组观察值留在 ``capture`` 上；失败**原样上抛**
      （不得包装、不得覆盖原始异常），抛出前把已观察到的值尽量填进 ``capture``；
    - ``ctx.cancel_check`` 在每次模型请求前、每次工具执行前被调用；
    - 工具全部只读；写事务里不得跑 loop（CONVENTIONS §3）。
    """

    name: str

    @property
    def tool_names(self) -> ToolNames:
        """这台引擎上模型看到的工具名（22-tool-layer §3.4）；实现可以是类属性。"""
        ...

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]: ...


__all__ = [
    "AgentLoop",
    "LoopCapture",
    "LoopName",
    "LoopRequest",
    "LoopResult",
    "LoopTool",
    "PrefixedToolNames",
    "ToolFunc",
    "ToolNames",
]
