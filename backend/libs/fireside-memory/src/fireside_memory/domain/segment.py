"""段（06-memory.md §2.1）：同一幕、同一（子）channel 的事件；INV-10 的类型级保证。"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from fireside_kernel.ids import ActId, EventId, SeatId, SubChannelId
from fireside_kernel.text import sha256_hex
from fireside_kernel.triple import Triple

logger = logging.getLogger(__name__)

SegmentKind = Literal["main", "private", "director", "adjudication", "ooc"]
INNER_MONOLOGUE = "inner_monologue"
_SUB_KINDS: tuple[str, ...] = ("private", "director", "adjudication", "ooc")
_EVENT_LABELS = {
    "speech": "台词",
    "action": "动作",
    "narration": "旁白",
    "direction_note": "导演指令",
    "adjudication_result": "裁定",
    "inner_monologue": "内心独白",
    "ooc": "桌外",
}
_SCOPE_LABELS = {"private": "私下", "director": "导演沟通", "adjudication": "裁定沟通", "ooc": "桌外沟通"}


class MixedSegmentError(ValueError):
    """构造段时混入了不同 ``(act_id, sub_channel_id)`` 的事件（INV-10，AC-MEM-04）。"""


@dataclass(frozen=True, kw_only=True)
class EventView:
    """角色可见事件的只读视图（来自 ``channel.visible_events``）；``speaker`` 为可解析的说话人名。"""

    id: EventId
    act_id: ActId
    seq: int
    kind: str
    text: str
    sub_channel_id: SubChannelId | None = None
    sub_channel_kind: str | None = None
    author_kind: str = "system"
    author_seat_id: SeatId | None = None
    speaker: str | None = None
    structured: Triple | None = None

    def line(self) -> str:
        """保留事件种类与交流场合；指令、台词不能被当作已经发生的动作。"""
        who = self.speaker or ""
        kind = _EVENT_LABELS.get(self.kind, "事件")
        scope = _SCOPE_LABELS.get(self.sub_channel_kind or "", "私下") if self.sub_channel_id else "公开"
        prefix = f"#{self.seq} [{kind}·{scope}]"
        return f"{prefix} {who}：{self.text}" if who else f"{prefix} {self.text}"


@dataclass(frozen=True, kw_only=True)
class Segment:
    act_id: ActId
    sub_channel_id: SubChannelId | None
    events: tuple[EventView, ...]
    kind: SegmentKind = "main"
    place_hint: str | None = None

    def __post_init__(self) -> None:
        if not self.events:
            raise MixedSegmentError("段不能为空")
        for e in self.events:
            if e.act_id != self.act_id or e.sub_channel_id != self.sub_channel_id:
                logger.error(
                    "mixed segment rejected: segment=(%s,%s) event=%s (%s,%s)",
                    self.act_id,
                    self.sub_channel_id,
                    e.id,
                    e.act_id,
                    e.sub_channel_id,
                )
                raise MixedSegmentError(
                    f"段 ({self.act_id}, {self.sub_channel_id}) 混入了 ({e.act_id}, {e.sub_channel_id}) 的事件 {e.id}"
                )
        seqs = [e.seq for e in self.events]
        if seqs != sorted(seqs):
            raise MixedSegmentError("段内事件必须按 seq 升序")

    @property
    def first_seq(self) -> int:
        return self.events[0].seq

    def content_hash(self) -> str:
        """按事件身份与实际渲染内容签名；类型、场合或说话人变化不能复用旧蒸馏。"""
        payload = json.dumps(
            [self.kind, self.place_hint, [(e.id, e.line()) for e in self.events]],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return sha256_hex(payload)[:32]

    def transcript(self) -> str:
        return "\n".join(e.line() for e in self.events)


def _segment_kind(sub_channel_id: SubChannelId | None, events: Sequence[EventView]) -> SegmentKind:
    if sub_channel_id is None:
        return "main"
    k = events[0].sub_channel_kind
    return k if k in _SUB_KINDS else "private"  # type: ignore[return-value]


def segmentize(events: Sequence[EventView], lineage: Sequence[ActId]) -> list[Segment]:
    """只按 ``(act_id, sub_channel_id)`` 分组；按 (血统位置, 段内首 seq) 排序。"""
    pos = {a: i for i, a in enumerate(lineage)}
    groups: dict[tuple[ActId, SubChannelId | None], list[EventView]] = {}
    for e in events:
        groups.setdefault((e.act_id, e.sub_channel_id), []).append(e)
    segs: list[Segment] = []
    for (act_id, sub_id), evs in groups.items():
        evs = sorted(evs, key=lambda x: x.seq)
        segs.append(Segment(act_id=act_id, sub_channel_id=sub_id, events=tuple(evs), kind=_segment_kind(sub_id, evs)))
    segs.sort(key=lambda s: (pos.get(s.act_id, len(pos)), s.first_seq))
    logger.debug("segmentize events=%d → segments=%d", len(events), len(segs))
    return segs


def inner_tail(events: Sequence[EventView], n: int) -> list[EventView]:
    """本角色的内心独白按 (血统位置, seq) 已有序；取最近 n 条（旧 → 新）。"""
    if n <= 0:
        return []
    return list(events)[-n:]
