"""幕仓库的内存实现。"""

from fireside_rehearsal.act import Act


class InMemoryActRepository:
    def __init__(self) -> None:
        self._acts: dict[str, Act] = {}

    def save_act(self, act: Act) -> None:
        self._acts[act.id] = act

    def get_act(self, act_id: str) -> Act | None:
        return self._acts.get(act_id)

    def list_acts(self, channel_id: str) -> list[Act]:
        return [a for a in self._acts.values() if a.channel_id == channel_id]

    def list_children(self, parent_act_id: str | None, channel_id: str) -> list[Act]:
        return [a for a in self._acts.values() if a.channel_id == channel_id and a.parent_act_id == parent_act_id]

    def delete_act(self, act_id: str) -> None:
        """仅用于弃掉草稿；已定稿的幕不可变，调用方负责保证。"""
        self._acts.pop(act_id, None)
