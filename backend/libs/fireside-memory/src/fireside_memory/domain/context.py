"""hydrate 的输出（06-memory.md §2.3 / §2.4）。全部不可变；``as_text()`` 确定性拼接。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from fireside_kernel.ids import ActId, EntityId, FactId, SeatId, SubChannelId
from fireside_kernel.text import act_no_zh
from fireside_kernel.triple import Triple

from fireside_memory.domain.segment import EventView

BlockForm = Literal["monologue", "distilled", "compacted"]
Retrieval = Literal["embedding", "lexical"]

BLOCK_SEPARATOR = "\n\n"


@dataclass(frozen=True, kw_only=True)
class ProfileBlock:
    """角色视图的档案（**不含** play_notes 与 sheet，那是驱动席专用）。"""

    entity_id: EntityId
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
    id: FactId
    statement: str
    structured: Triple | None = None
    born_act_id: ActId | None = None
    born_depth: int | None = None


@dataclass(frozen=True, kw_only=True)
class MemoryBlock:
    act_id: ActId
    act_depth: int
    scope_label: str
    text: str
    form: BlockForm = "monologue"
    sub_channel_id: SubChannelId | None = None
    last_act_id: ActId | None = None  # 压缩块的幕区间终点
    last_act_depth: int | None = None
    distilled: str | None = None  # 降级（b）用的蒸馏原文；不进 as_text

    def header(self) -> str:
        if self.last_act_depth is not None and self.last_act_depth != self.act_depth:
            return f"{act_no_zh(self.act_depth)}至{act_no_zh(self.last_act_depth)}·{self.scope_label}"
        return f"{act_no_zh(self.act_depth)}·{self.scope_label}"

    def as_text(self) -> str:
        return f"[{self.header()}] {self.text}"


@dataclass(frozen=True, kw_only=True)
class HistoryExcerpt:
    """从已可见历史中选出的完整事件；不把台词转成事实，也不重新解释受众。"""

    event: EventView
    act_depth: int

    def as_text(self) -> str:
        event = self.event
        source = (
            f"{act_no_zh(self.act_depth)} act_id={event.act_id} event_id={event.id} author_kind={event.author_kind}"
        )
        if event.author_seat_id:
            source += f" author_seat_id={event.author_seat_id}"
        if event.sub_channel_id:
            source += f" sub_channel_id={event.sub_channel_id}"
        return f"[{source}] {event.line()}"


@dataclass(frozen=True, kw_only=True)
class HistoryRecall:
    excerpts: tuple[HistoryExcerpt, ...] = ()
    candidate_count: int = 0
    matched_count: int = 0

    def as_text(self) -> str:
        coverage = (
            f"检索范围：{self.candidate_count}条可见历史；相关{self.matched_count}条，展示{len(self.excerpts)}条。"
            "其余未展示，不代表未发生。台词仅是当时的说法；动作记录当时经过，不保证状态延续至今。"
        )
        return "【历史原文片段】\n" + coverage + "\n" + "\n".join(e.as_text() for e in self.excerpts)


def render_context_parts(
    *,
    profile_text: str,
    facts: Sequence[FactView],
    beliefs: Sequence[str],
    blocks: Sequence[MemoryBlock],
    recent: Sequence[EventView],
    inner_thoughts: Sequence[str] = (),
    history_recall: HistoryRecall | None = None,
) -> tuple[str, ...]:
    """预算与实际输入共用标题、换行和块顺序。"""
    parts = [
        "【档案】\n" + profile_text,
        "【我知道的】\n" + "\n".join(f"- {f.statement}" for f in facts),
        "【我以为】\n" + "\n".join(f"- {b}" for b in beliefs),
        "【记忆】\n" + "\n".join(b.as_text() for b in blocks),
    ]
    if history_recall is not None:
        parts.append(history_recall.as_text())
    if inner_thoughts:
        parts.append("【我心里想过】\n" + "\n".join(f"- {t}" for t in inner_thoughts))
    parts.append("【本幕】\n" + "\n".join(e.line() for e in recent))
    return tuple(parts)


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
    history_recall_candidates: int = 0
    history_recall_matches: int = 0
    history_recall_selected: int = 0
    history_recall_omitted: int = 0


@dataclass(frozen=True, kw_only=True)
class HydratedContext:
    seat_id: SeatId
    entity_id: EntityId
    act_id: ActId
    upto_seq: int | None
    profile_block: ProfileBlock
    known_facts: tuple[FactView, ...] = ()
    beliefs: tuple[str, ...] = ()
    memory_segments: tuple[MemoryBlock, ...] = ()
    recent_raw_events: tuple[EventView, ...] = ()
    inner_thoughts: tuple[str, ...] = ()  # 本角色在这条线上最近的内心独白（20-agents.md §5）
    history_recall: HistoryRecall | None = None
    meta: HydrationMeta = field(default_factory=HydrationMeta)

    def as_text(self) -> str:
        """确定性拼接（块间固定分隔符）；仅供测试与 bench 做字面比对。``meta`` 不参与。"""
        return BLOCK_SEPARATOR.join(
            render_context_parts(
                profile_text=self.profile_block.as_text(),
                facts=self.known_facts,
                beliefs=self.beliefs,
                blocks=self.memory_segments,
                recent=self.recent_raw_events,
                inner_thoughts=self.inner_thoughts,
                history_recall=self.history_recall,
            )
        )


@dataclass(frozen=True, kw_only=True)
class HydrationEstimate:
    est_tokens: int = 0
    pending_distills: int = 0
    pending_monologues: int = 0
    pending_compacts: int = 0
