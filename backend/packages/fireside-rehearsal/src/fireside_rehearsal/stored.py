"""幕仓库：建在 fireside_store 集合上。"""

from fireside_store import Store

from fireside_rehearsal.act import Act


class StoredActRepository:
    def __init__(self, store: Store) -> None:
        self._acts = store.collection("acts", Act)

    def save_act(self, act: Act) -> None:
        self._acts.put(act)

    def get_act(self, act_id: str) -> Act | None:
        return self._acts.get(act_id)

    def list_acts(self, channel_id: str) -> list[Act]:
        return [a for a in self._acts if a.channel_id == channel_id]

    def list_children(self, parent_act_id: str | None, channel_id: str) -> list[Act]:
        return [a for a in self._acts if a.channel_id == channel_id and a.parent_act_id == parent_act_id]

    def list_drafts(self, branch_id: str) -> list[Act]:
        return [a for a in self._acts if a.branch_id == branch_id and not a.committed]

    def delete_act(self, act_id: str) -> None:
        """仅用于弃掉草稿；已定稿的幕不可变，调用方负责保证。"""
        self._acts.delete(act_id)
