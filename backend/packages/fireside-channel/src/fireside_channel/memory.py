"""内存实现。MVP：只有主 channel（子 channel 的开辟 / 降级摘要未实装）。"""

from collections import defaultdict
from collections.abc import Callable

from fireside_world import CharacterProfile

from fireside_channel.channel import Channel
from fireside_channel.event import Event
from fireside_channel.screen import Message
from fireside_channel.seat import Seat


class InMemoryChannelRepository:
    def __init__(self) -> None:
        self._channels: dict[str, Channel] = {}
        self._seats: dict[str, Seat] = {}

    def save_channel(self, channel: Channel) -> None:
        self._channels[channel.id] = channel

    def get_channel(self, channel_id: str) -> Channel | None:
        return self._channels.get(channel_id)

    def list_channels(self) -> list[Channel]:
        return [c for c in self._channels.values() if c.kind is None]

    def list_sub_channels(self, parent_id: str) -> list[Channel]:
        return [c for c in self._channels.values() if c.parent_id == parent_id]

    def save_seat(self, seat: Seat) -> None:
        self._seats[seat.id] = seat

    def list_seats(self, channel_id: str) -> list[Seat]:
        return [s for s in self._seats.values() if s.channel_id == channel_id]


class InMemoryPublicScreen:
    def __init__(self) -> None:
        self._by_act: dict[str, list[Message]] = defaultdict(list)

    def append(self, message: Message) -> None:
        self._by_act[message.act_id].append(message)

    def list_by_act(self, channel_id: str, act_id: str) -> list[Message]:
        return sorted(
            (m for m in self._by_act[act_id] if m.channel_id == channel_id),
            key=lambda m: m.seq,
        )

    def delete_by_act(self, act_id: str) -> None:
        """弃掉一幕草稿时清理。已定稿的幕不可变，调用方负责保证。"""
        self._by_act.pop(act_id, None)


class InMemoryEventLog:
    def __init__(self) -> None:
        self._by_act: dict[str, list[Event]] = defaultdict(list)

    def append(self, event: Event) -> None:
        self._by_act[event.act_id].append(event)

    def list_by_act(self, channel_id: str, act_id: str) -> list[Event]:
        return [e for e in self._by_act[act_id] if e.channel_id == channel_id]

    def delete_by_act(self, act_id: str) -> None:
        self._by_act.pop(act_id, None)


class LineageHydrator:
    """MVP hydration：主 channel 全员可见，投影 = lineage 上每幕的公屏拼接。

    子 channel 实装后，这里按成员资格过滤到"该角色所在的 channel 集合"。
    """

    def __init__(self, screen: InMemoryPublicScreen, lineage: Callable[[str], list[str]]) -> None:
        self._screen = screen
        self._lineage = lineage

    def hydrate(
        self,
        character: CharacterProfile,
        channel: Channel,
        at_act_id: str,
    ) -> list[Message]:
        messages: list[Message] = []
        for act_id in self._lineage(at_act_id):
            messages.extend(self._screen.list_by_act(channel.id, act_id))
        return messages
