"""可见性查询（03-domain-model.md §11.4，05-channel.md §4.7）。INV-1：角色可见事件只从这里来。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from fireside_kernel.errors import NotFound, VisibilityDenied

from fireside_channel.domain.model import Event, ScreenAct, SubChannel
from fireside_channel.domain.ports import ChannelUow

logger = logging.getLogger(__name__)


def visible_events(
    uow: ChannelUow, seat_id: str, act_ids: Sequence[str], upto: tuple[str, int] | None = None
) -> list[Event]:
    """受众快照含该席位的事件；``upto=(当前幕, seq)`` 只截当前幕。按 (血统位置, seq) 排序。"""
    events = list(uow.events.visible(seat_id, act_ids, upto))
    logger.debug("visible events seat=%s acts=%d → %d", seat_id, len(act_ids), len(events))
    return events


def author_view_events(uow: ChannelUow, act_ids: Sequence[str]) -> list[Event]:
    return list(uow.events.by_acts(act_ids))


def screen(uow: ChannelUow, act_ids: Sequence[str], as_seat: str | None = None) -> list[ScreenAct]:
    src = visible_events(uow, as_seat, act_ids) if as_seat else author_view_events(uow, act_ids)
    grouped: dict[str, list[Event]] = {a: [] for a in act_ids}
    for e in src:
        grouped.setdefault(e.act_id, []).append(e)
    return [ScreenAct(act_id=a, events=grouped.get(a, [])) for a in act_ids]


@dataclass(frozen=True, kw_only=True)
class SubChannelDetail:
    sub_channel: SubChannel
    events: list[Event] = field(default_factory=list)


def sub_channel_detail(uow: ChannelUow, sub_id: str, as_seat: str | None = None) -> SubChannelDetail:
    s = uow.sub_channels.get(sub_id)
    if s is None:
        raise NotFound("sub_channel", sub_id)
    if as_seat and as_seat not in s.member_seat_ids:
        raise VisibilityDenied("这段私下场次不在你的视角里", {"sub_channel_id": sub_id})
    return SubChannelDetail(sub_channel=s, events=list(uow.events.by_sub_channel(sub_id)))


def requests(uow: ChannelUow, act_id: str) -> list[Event]:
    return list(uow.events.requests(act_id))
