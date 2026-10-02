"""hydrate 的输出（06-memory.md §2.3 / §2.4）。全部不可变；``as_text()`` 确定性拼接。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from fireside_kernel.text import act_no_zh
from fireside_kernel.triple import Triple

from fireside_memory.domain.segment import EventView

BlockForm = Literal["monologue", "distilled", "compacted"]
Retrieval = Literal["embedding", "lexical"]

BLOCK_SEPARATOR = "\n\n"


@dataclass(frozen=True, kw_only=True)
class ProfileBlock:
    """角色视图的档案（**不含** play_notes 与 sheet，那是驱动席专用）。"""

    entity_id: str
    name: str
    aliases: tuple[str, ...] = ()
    persona: str = ""
    voice: str = ""
    motivation: str = ""

    def as_text(self) -> str:
        lines = [f"名字：{self.name}"]
        if self.aliases:
            lines.append(f"别名：{'、'.join(self.aliases)}")
        if self.persona:
            lines.append(f"性格：{self.persona}")
        if self.voice:
            lines.append(f"口吻：{self.voice}")
        if self.motivation:
            lines.append(f"动机：{self.motivation}")
        return "\n".join(lines)


@dataclass(frozen=True, kw_only=True)
class FactView:
    id: str
    statement: str
    structured: Triple | None = None
    born_act_id: str | None = None
    born_depth: int | None = None


@dataclass(frozen=True, kw_only=True)
class MemoryBlock:
    act_id: str
    act_depth: int
    scope_label: str
    text: str
    form: BlockForm = "monologue"
    sub_channel_id: str | None = None
    last_act_id: str | None = None  # 压缩块的幕区间终点
    last_act_depth: int | None = None
    distilled: str | None = None  # 降级（b）用的蒸馏原文；不进 as_text

    def header(self) -> str:
        if self.last_act_depth is not None and self.last_act_depth != self.act_depth:
            return f"{act_no_zh(self.act_depth)}至{act_no_zh(self.last_act_depth)}·{self.scope_label}"
        return f"{act_no_zh(self.act_depth)}·{self.scope_label}"

    def as_text(self) -> str:
        return f"[{self.header()}] {self.text}"


@dataclass(frozen=True, kw_only=True)
class HydrationMeta:
    tokens_total: int = 0
    tokens_by_block: Mapping[str, int] = field(default_factory=dict)
    cache_hits: int = 0
    cache_misses: int = 0
    llm_calls: int = 0
    truncated: tuple[str, ...] = ()
    model_id: str = ""
    retrieval: Retrieval = "lexical"


@dataclass(frozen=True, kw_only=True)
class HydratedContext:
    seat_id: str
    entity_id: str
    act_id: str
    upto_seq: int | None
    profile_block: ProfileBlock
    known_facts: tuple[FactView, ...] = ()
    beliefs: tuple[str, ...] = ()
    memory_segments: tuple[MemoryBlock, ...] = ()
    recent_raw_events: tuple[EventView, ...] = ()
    inner_thoughts: tuple[str, ...] = ()  # 本角色在这条线上最近的内心独白（20-agents.md §5）
    meta: HydrationMeta = field(default_factory=HydrationMeta)

    def as_text(self) -> str:
        """确定性拼接（块间固定分隔符）；仅供测试与 bench 做字面比对。``meta`` 不参与。"""
        parts = ["【档案】\n" + self.profile_block.as_text()]
        parts.append("【我知道的】\n" + "\n".join(f"- {f.statement}" for f in self.known_facts))
        parts.append("【我以为】\n" + "\n".join(f"- {b}" for b in self.beliefs))
        parts.append("【记忆】\n" + "\n".join(b.as_text() for b in self.memory_segments))
        if self.inner_thoughts:
            parts.append("【我心里想过】\n" + "\n".join(f"- {t}" for t in self.inner_thoughts))
        parts.append("【本幕】\n" + "\n".join(e.line() for e in self.recent_raw_events))
        return BLOCK_SEPARATOR.join(parts)


@dataclass(frozen=True, kw_only=True)
class HydrationEstimate:
    est_tokens: int = 0
    pending_distills: int = 0
    pending_monologues: int = 0
    pending_compacts: int = 0
