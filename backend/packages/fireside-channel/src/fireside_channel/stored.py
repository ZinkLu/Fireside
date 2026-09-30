"""建在 fireside_store 集合上的实现。子 channel 的开辟 / 关闭由推演循环驱动。"""

from collections.abc import Callable

from fireside_store import Store

from fireside_channel.channel import Channel, SubChannelKind
from fireside_channel.event import Event
from fireside_channel.screen import Message
from fireside_channel.seat import Seat


class StoredChannelRepository:
    def __init__(self, store: Store) -> None:
        self._channels = store.collection("channels", Channel)
        self._seats = store.collection("seats", Seat)

    def save_channel(self, channel: Channel) -> None:
        self._channels.put(channel)

    def get_channel(self, channel_id: str) -> Channel | None:
        return self._channels.get(channel_id)

    def list_channels(self, world_id: str | None = None) -> list[Channel]:
        return [c for c in self._channels if c.kind is None and (world_id is None or c.world_id == world_id)]

    def list_sub_channels(self, parent_id: str, act_id: str | None = None) -> list[Channel]:
        return [
            c for c in self._channels if c.parent_id == parent_id and (act_id is None or c.attached_act_id == act_id)
        ]

    def delete_channel(self, channel_id: str) -> None:
        self._channels.delete(channel_id)

    def save_seat(self, seat: Seat) -> None:
        self._seats.put(seat)

    def get_seat(self, seat_id: str) -> Seat | None:
        return self._seats.get(seat_id)

    def list_seats(self, channel_id: str) -> list[Seat]:
        return [s for s in self._seats if s.channel_id == channel_id]

    def delete_seat(self, seat_id: str) -> None:
        self._seats.delete(seat_id)


class StoredPublicScreen:
    def __init__(self, store: Store) -> None:
        self._messages = store.collection("messages", Message)

    def append(self, message: Message) -> None:
        self._messages.put(message)

    def list_by_act(self, act_id: str, channel_ids: set[str] | None = None) -> list[Message]:
        return sorted(
            (m for m in self._messages if m.act_id == act_id and (channel_ids is None or m.channel_id in channel_ids)),
            key=lambda m: m.seq,
        )

    def delete_by_act(self, act_id: str, from_seq: int = 0) -> None:
        self._messages.delete_where(lambda m: m.act_id == act_id and m.seq >= from_seq)


class StoredEventLog:
    def __init__(self, store: Store) -> None:
        self._events = store.collection("events", Event)

    def append(self, event: Event) -> None:
        self._events.put(event)

    def list_by_act(self, act_id: str) -> list[Event]:
        return sorted((e for e in self._events if e.act_id == act_id), key=lambda e: e.seq)

    def delete_by_act(self, act_id: str, from_seq: int = 0) -> None:
        self._events.delete_where(lambda e: e.act_id == act_id and e.seq >= from_seq)


# 角色以成员身份可见的子 channel 类型。裁定子 channel 只有驱动席，不在其列。
_MEMBER_VISIBLE = {SubChannelKind.PRIVATE, SubChannelKind.DIRECTOR, SubChannelKind.OOC}


class MembershipHydrator:
    """投影 = lineage 上每幕、过滤到该角色有成员资格的 channel 的消息。"""

    def __init__(
        self,
        screen: StoredPublicScreen,
        channels: StoredChannelRepository,
        lineage: Callable[[str], list[str]],
    ) -> None:
        self._screen = screen
        self._channels = channels
        self._lineage = lineage

    def visible_channel_ids(self, character_id: str, channel: Channel) -> set[str]:
        visible = {channel.id}
        for sub in self._channels.list_sub_channels(channel.id):
            if sub.kind in _MEMBER_VISIBLE and character_id in sub.member_character_ids:
                visible.add(sub.id)
        return visible

    def hydrate(
        self,
        character_id: str,
        channel: Channel,
        at_act_id: str | None,
        draft_act_id: str | None = None,
    ) -> list[Message]:
        visible = self.visible_channel_ids(character_id, channel)
        act_ids = self._lineage(at_act_id) if at_act_id else []
        if draft_act_id:
            act_ids = [*act_ids, draft_act_id]
        messages: list[Message] = []
        for act_id in act_ids:
            messages.extend(self._screen.list_by_act(act_id, visible))
        return messages
