"""端口的网关实现（06-memory.md §3.1）：蒸馏 / 独白 / 压缩 / 嵌入 / 计数全部经 ``fireside_llm.Gateway``。

每次调用都带调用方给的 ``CallContext``（账本归因，INV-9）。``fireside_llm`` 的符号在调用时才导入，
使 memory 的领域层与测试替身不依赖网关的具体实现。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from fireside_memory.config import MemoryConfig
from fireside_memory.domain.context import ProfileBlock
from fireside_memory.domain.segment import Segment

logger = logging.getLogger(__name__)

PURPOSE_DISTILL = "distill"
PURPOSE_MONOLOGUE = "monologue"
PURPOSE_EMBED = "embed"

_SCOPE_ZH = {"main": "公开场合", "private": "私下", "director": "幕前指令", "adjudication": "裁定", "ooc": "桌外"}

DISTILL_SYSTEM = (
    "你是记录员。把下面这一段发生的事概括成第三人称的客观摘要，只写发生了什么。\n"
    "规则：只概括本段内容；不得引入段外的任何信息、推测或评价；人名、地名与关键物件保留原文写法；"
    "按发生顺序；不超过原文篇幅。"
)
MONOLOGUE_SYSTEM = (
    "把下面这段客观摘要改写成「{name}」的第一人称回忆。\n"
    "规则：只用摘要里有的信息；不补充{name}不可能知道的事；人名与物件保留原文；口吻贴合人物：{persona}"
)
COMPACT_SYSTEM = (
    "把「{name}」的几段回忆压缩成一段更短的第一人称回忆。只保留与人物关系、承诺、秘密、物件去向有关的内容；"
    "不得引入新信息；人名与物件保留原文。"
)


def _messages(system: str, user: str) -> list[Any]:
    from fireside_llm import Message

    return [Message(role="system", content=system), Message(role="user", content=user)]


def _ctx(attribution: Any) -> Any:
    if attribution is not None:
        return attribution
    from fireside_llm import CallContext

    return CallContext()


def _text(out: Any) -> str:
    return out if isinstance(out, str) else str(out)


class _GatewayPort:
    purpose: str = PURPOSE_DISTILL

    def __init__(self, gateway: Any, config: MemoryConfig | None = None) -> None:
        self._gateway = gateway
        self._config = config or MemoryConfig()
        self.prompt_version = self._config.prompt_version

    def model_for(self, attribution: Any) -> str:
        spec = self._gateway.resolve_model(self.purpose, _ctx(attribution))
        return str(getattr(spec, "id", spec))


class GatewayDistiller(_GatewayPort):
    purpose = PURPOSE_DISTILL

    def distill(self, segment: Segment, attribution: Any) -> str:
        scope = _SCOPE_ZH.get(segment.kind, "公开场合")
        place = f"（{segment.place_hint}）" if segment.place_hint else ""
        user = f"场合：{scope}{place}\n{segment.transcript()}"
        logger.debug(
            "distill call act=%s sub=%s events=%d", segment.act_id, segment.sub_channel_id, len(segment.events)
        )
        out, _usage = self._gateway.call(
            self.purpose,
            _messages(DISTILL_SYSTEM, user),
            ctx=_ctx(attribution),
            max_tokens=self._config.distill_max_tokens,
            temperature=self._config.temperature,
        )
        return _text(out).strip()


class GatewayMonologuer(_GatewayPort):
    purpose = PURPOSE_MONOLOGUE

    def rewrite(self, distilled: str, profile: ProfileBlock, attribution: Any) -> str:
        system = MONOLOGUE_SYSTEM.format(name=profile.name, persona=profile.persona or profile.voice or "自然")
        logger.debug("monologue call entity=%s", profile.entity_id)
        out, _usage = self._gateway.call(
            self.purpose,
            _messages(system, distilled),
            ctx=_ctx(attribution),
            max_tokens=self._config.monologue_max_tokens,
            temperature=self._config.temperature,
        )
        return _text(out).strip()


class GatewayCompactor(_GatewayPort):
    purpose = PURPOSE_DISTILL

    def compact(self, blocks: Sequence[str], profile: ProfileBlock, attribution: Any) -> str:
        system = COMPACT_SYSTEM.format(name=profile.name)
        logger.debug("compact call entity=%s blocks=%d", profile.entity_id, len(blocks))
        out, _usage = self._gateway.call(
            self.purpose,
            _messages(system, "\n\n".join(blocks)),
            ctx=_ctx(attribution),
            max_tokens=self._config.compact_max_tokens,
            temperature=self._config.temperature,
        )
        return _text(out).strip()


class GatewayEmbedder(_GatewayPort):
    purpose = PURPOSE_EMBED

    def embed(self, texts: Sequence[str], attribution: Any) -> Sequence[Sequence[float]]:
        logger.debug("embed call texts=%d", len(texts))
        return self._gateway.embed(list(texts), ctx=_ctx(attribution))


class GatewayTokenCounter:
    def __init__(self, gateway: Any) -> None:
        self._gateway = gateway

    def count(self, text: str, model_id: str) -> int:
        return int(self._gateway.estimate_tokens(text, model_id))


class CharTokenCounter:
    """无网关时的回退计数：CJK 每字约 1 token，其余每 4 字符约 1 token。确定性。"""

    def count(self, text: str, model_id: str) -> int:
        cjk = sum(1 for c in text if ord(c) > 0x2E7F)
        return cjk + (len(text) - cjk + 3) // 4
