"""受众快照（§2.6，INV-1 核心）、合法组合表（§2.5）、降级摘要（§2.7，D-013）。全部纯函数。"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from fireside_kernel.ids import SeatId

from fireside_channel.domain.model import ActCast, Author, Event, SubChannel

# (kind, scope, author.kind) 合法组合；scope = main | private | director | adjudication | ooc
ALLOWED: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("narration", "main", "driver"),
        ("narration", "main", "system"),
        ("narration", "private", "driver"),
        ("narration", "private", "system"),
        ("narration", "adjudication", "driver"),
        ("narration", "adjudication", "system"),
        ("speech", "main", "seat"),
        ("action", "main", "seat"),
        ("speech", "private", "seat"),
        ("action", "private", "seat"),
        ("direction_note", "director", "driver"),
        ("degraded_summary", "main", "system"),
        ("adjudication_process", "adjudication", "system"),
        ("adjudication_process", "adjudication", "driver"),
        ("adjudication_result", "main", "system"),
        ("ooc", "ooc", "seat"),
        ("request", "main", "seat"),
        ("inner_monologue", "main", "seat"),
        ("inner_monologue", "private", "seat"),
        *(("system", s, "system") for s in ("main", "private", "director", "adjudication", "ooc")),
    }
)


#: 只有作者本人能看见的事件（受众 = 作者席位；驱动席也不在内，作者视图另算）。
PRIVATE_TO_AUTHOR: frozenset[str] = frozenset({"inner_monologue"})


def audience(
    kind: str, sub: SubChannel | None, cast: ActCast, driver_seat_id: SeatId, author_seat_id: SeatId | None = None
) -> tuple[SeatId, ...]:
    if kind in PRIVATE_TO_AUTHOR:
        if not author_seat_id:
            raise ValueError(f"{kind} needs a seat author")
        return (author_seat_id,)
    if kind == "request":
        return (driver_seat_id,)
    if sub is not None:
        return tuple(sorted(sub.member_seat_ids))
    return tuple(sorted(set(cast.present_seat_ids) | {driver_seat_id}))


def visible_to_all(event: Event, seat_ids: Collection[SeatId]) -> bool:
    """主公屏上、受众快照覆盖全部给定席位的事件：任何席位都看得见的公共内容（INV-1）。

    私下场次、内心独白、导演备注与受限受众的事件都不满足；没有席位时没有"公共"可言，一律不算。
    """
    return bool(seat_ids) and event.sub_channel_id is None and set(seat_ids) <= set(event.audience_seat_ids)


ACTION_PHRASES: tuple[str, ...] = (
    "低声交谈了片刻",
    "短暂交谈了几句",
    "交换了什么东西",
    "起了一阵争执",
    "一同离开了片刻",
    "默默对视",
    "递了张纸条",
    "低声笑了几声",
)
CUE_WORDS: tuple[str, ...] = ("神色紧张", "面带笑意", "面色凝重", "若无其事")


def safe_index(idx: object, n: int) -> int:
    """分类失败 / 越界 / 不是整数 → 0。绝不阻塞。"""
    return idx if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < n else 0


def render_degraded_summary(
    names: Sequence[str],
    place: str,
    phrase_idx: int,
    cue_idx: int | None,
    phrases: Sequence[str] = ACTION_PHRASES,
    cues: Sequence[str] = CUE_WORDS,
) -> str:
    """``〔{names}在{place}{phrase}{cue}〕``：每个槽位都来自封闭集合。"""
    cue = f"，{cues[cue_idx]}" if cue_idx is not None else ""
    return f"〔{'与'.join(names)}在{place}{phrases[phrase_idx]}{cue}〕"


def resolve_author_seat(author: Author, driver_seat_id: SeatId) -> SeatId | None:
    if author.kind == "seat":
        return author.seat_id
    if author.kind == "driver":
        return driver_seat_id
    return None
