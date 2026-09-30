"""建在 fireside_store 集合上的实现：DAG 落库，不是 git 文件存储（ADR-0001）。"""

from collections.abc import Callable

from fireside_store import Store
from fireside_world import Fact, Layer, Wikipedia, new_id

from fireside_timeline.timeline import Branch, CanonPointer


class StoredTimeline:
    """幕的 parent 关系由 rehearsal 域持有，这里通过 get_parent 回调读取（跨域用 id）。"""

    def __init__(self, store: Store, get_parent: Callable[[str], str | None]) -> None:
        self._branches = store.collection("branches", Branch)
        self._canon = store.collection("canon", CanonPointer)
        self._get_parent = get_parent
        self._wikipedia: Wikipedia | None = None

    def attach_wikipedia(self, wikipedia: Wikipedia) -> None:
        """cherry-pick 需要写设定库；构造有环，启动时注入。"""
        self._wikipedia = wikipedia

    def create_branch(self, channel_id: str, from_act_id: str | None, name: str) -> Branch:
        branch = Branch(channel_id=channel_id, name=name, tip_act_id=from_act_id)
        self._branches.put(branch)
        if self._canon.get(channel_id) is None:
            self._canon.put(CanonPointer(id=channel_id, branch_id=branch.id))  # 第一条线自动成为正传
        return branch

    def list_branches(self, channel_id: str) -> list[Branch]:
        return [b for b in self._branches if b.channel_id == channel_id]

    def get_branch(self, branch_id: str) -> Branch | None:
        return self._branches.get(branch_id)

    def canon(self, channel_id: str) -> Branch | None:
        pointer = self._canon.get(channel_id)
        return self._branches.get(pointer.branch_id) if pointer else None

    def set_canon(self, branch_id: str) -> None:
        branch = self._require(branch_id)
        self._canon.put(CanonPointer(id=branch.channel_id, branch_id=branch.id))

    def rename_branch(self, branch_id: str, name: str) -> Branch:
        branch = self._require(branch_id).model_copy(update={"name": name})
        self._branches.put(branch)
        return branch

    def commit(self, branch_id: str, act_id: str) -> None:
        branch = self._require(branch_id)
        parent = self._get_parent(act_id)
        if parent != branch.tip_act_id:
            raise ValueError("这一幕不是从当前线的最新一幕接下去的，无法定稿")
        self._branches.put(branch.model_copy(update={"tip_act_id": act_id}))

    def lineage(self, act_id: str) -> list[str]:
        chain: list[str] = []
        cursor: str | None = act_id
        while cursor is not None:
            chain.append(cursor)
            cursor = self._get_parent(cursor)
        chain.reverse()
        return chain

    def fork_point(self, act_a: str | None, act_b: str | None) -> str | None:
        chain_a = self.lineage(act_a) if act_a else []
        chain_b = self.lineage(act_b) if act_b else []
        common: str | None = None
        for a, b in zip(chain_a, chain_b, strict=False):
            if a != b:
                break
            common = a
        return common

    def cherry_pick_fact(self, fact_id: str, to_branch_id: str) -> Fact:
        if self._wikipedia is None:
            raise RuntimeError("timeline 未注入 wikipedia")
        fact = self._wikipedia.get_fact(fact_id)
        if fact is None:
            raise KeyError(fact_id)
        branch = self._require(to_branch_id)
        if fact.layer is Layer.WORLD:
            raise ValueError("属于世界的设定在每条平行线上都生效，不需要带过去")
        if fact.channel_id != branch.channel_id:
            raise ValueError("只能在同一部剧本的平行线之间带设定")
        if branch.tip_act_id is None:
            raise ValueError("这条平行线还没有定稿的幕，无处安放这条设定")
        if fact.born_act_id in self.lineage(branch.tip_act_id):
            raise ValueError("这条设定在这条平行线上已经生效")
        picked = fact.model_copy(update={"id": new_id(), "born_act_id": branch.tip_act_id})
        self._wikipedia.add_fact(picked)
        return picked

    def _require(self, branch_id: str) -> Branch:
        branch = self._branches.get(branch_id)
        if branch is None:
            raise KeyError(branch_id)
        return branch
