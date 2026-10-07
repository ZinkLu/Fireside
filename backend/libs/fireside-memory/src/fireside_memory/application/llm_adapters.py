"""端口的网关实现（06-memory.md §3.1）：蒸馏 / 独白 / 压缩 / 嵌入 / 计数全部经 ``fireside_llm.Gateway``。

每次调用都带调用方给的 ``CallContext``（账本归因，INV-9）。网关调用是 ``async``（``await gateway.call(...)`` /
``await gateway.embed(...)``）；``resolve_model`` / ``estimate_tokens`` 是纯计算，同步。
适配器只依赖 ``MemoryGateway`` 这个结构化端口（``fireside_llm.Gateway`` 满足；测试可用替身）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol

from fireside_llm import CallContext, Message

from fireside_memory.config import MemoryConfig
from fireside_memory.domain.context import ProfileBlock
from fireside_memory.domain.segment import Segment

logger = logging.getLogger(__name__)

PURPOSE_DISTILL = "distill"
PURPOSE_MONOLOGUE = "monologue"
PURPOSE_EMBED = "embed"
_EVENT_SEMANTICS_VERSION = "event-semantics-v2"
_TEXT_COMPLETENESS_VERSION = "complete-text-v1"
_DISTILL_BUDGET_VERSION = "distill-budget-v1"

_SCOPE_ZH = {"main": "公开场合", "private": "私下", "director": "幕前指令", "adjudication": "裁定", "ooc": "桌外"}

DISTILL_SYSTEM = (
    "你是记录员。把下面这一段发生的事概括成第三人称的客观摘要，只写发生了什么。\n"
    "规则：只概括本段内容；不得引入段外的任何信息、推测或评价；人名、地名与关键物件保留原文写法；"
    "先通读完整段落，再将要点写成简短的一段，不逐句或逐动作复述。"
    "优先保留新增说法的作者与不确定性、条件性承诺、关键关系、物件去向、实际位置等状态变化和未决问题。"
    "合并重复追问与同义反复，省略不改变状态且没有新增信息的动作细节；"
    "选中的信息按发生顺序组织，兼顾整段，不因信息出现在后半段就遗漏。"
    "保留事件类型与场合：台词中的自述、打算和承诺只归于说话人；导演指令只记录要求或建议，"
    "不能改写成已执行的动作；转述保留谁称谁说，提问不能改写成事实；私下交流不能改成公开披露。"
)
MONOLOGUE_SYSTEM = (
    "把下面这段客观摘要改写成「{name}」的第一人称回忆。\n"
    "规则：只用摘要里有的信息；不补充{name}不可能知道的事；人名与物件保留原文；口吻贴合人物：{persona}。"
    "保留说话人、交流场合及是否已经发生的区别；别人的说法不变成亲历，指令和承诺不变成已完成动作。"
)
COMPACT_SYSTEM = (
    "把「{name}」的几段回忆压缩成一段更短的第一人称回忆。只保留与人物关系、承诺、秘密、物件去向有关的内容；"
    "不得引入新信息；人名与物件保留原文。保留说法、指令、承诺与已发生动作的区别，以及公开/私下场合。"
)


class ModelRef(Protocol):
    @property
    def id(self) -> str: ...


class MemoryGateway(Protocol):
    """memory 用到的网关子集（``fireside_llm.Gateway`` 结构化满足）。"""

    def resolve_model(self, purpose: str, ctx: CallContext) -> ModelRef: ...

    def estimate_tokens(self, text: str, model_id: str | None = None) -> int: ...

    async def call(
        self,
        purpose: str,
        messages: Sequence[Message],
        *,
        ctx: CallContext,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> tuple[object, object]: ...

    async def embed(self, texts: Sequence[str], *, ctx: CallContext) -> list[list[float]]: ...


def _messages(system: str, user: str) -> list[Message]:
    return [Message(role="system", content=system), Message(role="user", content=user)]


def _ctx(attribution: CallContext | None) -> CallContext:
    return attribution if attribution is not None else CallContext()


def _text(out: object) -> str:
    return out if isinstance(out, str) else str(out)


class _GatewayPort:
    purpose: str = PURPOSE_DISTILL

    def __init__(self, gateway: MemoryGateway, config: MemoryConfig | None = None) -> None:
        self._gateway = gateway
        self._config = config or MemoryConfig()
        self.prompt_version: str = (
            f"{self._config.prompt_version}:{_EVENT_SEMANTICS_VERSION}:{_TEXT_COMPLETENESS_VERSION}"
        )

    def model_for(self, attribution: CallContext | None) -> str:
        return self._gateway.resolve_model(self.purpose, _ctx(attribution)).id


class GatewayDistiller(_GatewayPort):
    purpose = PURPOSE_DISTILL

    def __init__(self, gateway: MemoryGateway, config: MemoryConfig | None = None) -> None:
        super().__init__(gateway, config)
        self.prompt_version += f":{_DISTILL_BUDGET_VERSION}:max{self._config.distill_max_tokens}"

    async def distill(self, segment: Segment, attribution: CallContext | None) -> str:
        scope = _SCOPE_ZH.get(segment.kind, "公开场合")
        place = f"（{segment.place_hint}）" if segment.place_hint else ""
        user = f"场合：{scope}{place}\n{segment.transcript()}"
        max_tokens = self._config.distill_max_tokens
        system = (
            f"{DISTILL_SYSTEM}\n本次输出上限为 {max_tokens} tokens；"
            f"请以约 {max_tokens // 2} tokens 为篇幅目标，留出完整收尾的余量。"
        )
        logger.debug(
            "distill call act=%s sub=%s events=%d", segment.act_id, segment.sub_channel_id, len(segment.events)
        )
        out, _usage = await self._gateway.call(
            self.purpose,
            _messages(system, user),
            ctx=_ctx(attribution),
            max_tokens=max_tokens,
            temperature=self._config.temperature,
        )
        return _text(out).strip()


class GatewayMonologuer(_GatewayPort):
    purpose = PURPOSE_MONOLOGUE

    def __init__(self, gateway: MemoryGateway, config: MemoryConfig | None = None) -> None:
        super().__init__(gateway, config)
        self.prompt_version += f":monologue-budget-v1:max{self._config.monologue_max_tokens}"

    async def rewrite(self, distilled: str, profile: ProfileBlock, attribution: CallContext | None) -> str:
        system = MONOLOGUE_SYSTEM.format(name=profile.name, persona=profile.persona or profile.voice or "自然")
        logger.debug("monologue call entity=%s", profile.entity_id)
        out, _usage = await self._gateway.call(
            self.purpose,
            _messages(system, distilled),
            ctx=_ctx(attribution),
            max_tokens=self._config.monologue_max_tokens,
            temperature=self._config.temperature,
        )
        return _text(out).strip()


class GatewayCompactor(_GatewayPort):
    purpose = PURPOSE_DISTILL

    def __init__(self, gateway: MemoryGateway, config: MemoryConfig | None = None) -> None:
        super().__init__(gateway, config)
        self.prompt_version += f":compact-budget-v1:max{self._config.compact_max_tokens}"

    async def compact(self, blocks: Sequence[str], profile: ProfileBlock, attribution: CallContext | None) -> str:
        system = COMPACT_SYSTEM.format(name=profile.name)
        logger.debug("compact call entity=%s blocks=%d", profile.entity_id, len(blocks))
        out, _usage = await self._gateway.call(
            self.purpose,
            _messages(system, "\n\n".join(blocks)),
            ctx=_ctx(attribution),
            max_tokens=self._config.compact_max_tokens,
            temperature=self._config.temperature,
        )
        return _text(out).strip()


class GatewayEmbedder(_GatewayPort):
    purpose = PURPOSE_EMBED

    async def embed(self, texts: Sequence[str], attribution: CallContext | None) -> Sequence[Sequence[float]]:
        logger.debug("embed call texts=%d", len(texts))
        return await self._gateway.embed(list(texts), ctx=_ctx(attribution))


class GatewayTokenCounter:
    def __init__(self, gateway: MemoryGateway) -> None:
        self._gateway = gateway

    def count(self, text: str, model_id: str) -> int:
        return self._gateway.estimate_tokens(text, model_id)


class CharTokenCounter:
    """无网关时的回退计数：CJK 每字约 1 token，其余每 4 字符约 1 token。确定性。"""

    def count(self, text: str, model_id: str) -> int:
        cjk = sum(1 for c in text if ord(c) > 0x2E7F)
        return cjk + (len(text) - cjk + 3) // 4
