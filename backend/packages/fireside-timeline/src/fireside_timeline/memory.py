"""内存实现：DAG 落库（此处为 dict），不是 git 文件存储（ADR-0001）。"""

from collections.abc import Callable

from fireside_world import Fact, Wikipedia, new_id

from fireside_timeline.timeline import Branch


class InMemoryTimeline:
    """幕的 parent 关系由 rehearsal 域持有，这里通过 get_parent 回调读取（跨域用 id）。"""

    def __init__(self, get_parent: Callable[[str], str | None]) -> None:
        self._branches: dict[str, Branch] = {}
        self._canon: dict[str, str] = {}  # channel_id -> branch_id
        self._get_parent = get_parent
        self._wikipedia: Wikipedia | None = None

    def attach_wikipedia(self, wikipedia: Wikipedia) -> None:
        """cherry-pick 需要写设定库；构造有环，启动时注入。"""
        self._wikipedia = wikipedia

    def create_branch(self, channel_id: str, from_act_id: str | None, name: str) -> Branch:
        branch = Branch(channel_id=channel_id, name=name, tip_act_id=from_act_id)
        self._branches[branch.id] = branch
        if channel_id not in self._canon:
            self._canon[channel_id] = branch.id  # 第一条线自动成为正传
        return branch

    def list_branches(self, channel_id: str) -> list[Branch]:
        return [b for b in self._branches.values() if b.channel_id == channel_id]

    def get_branch(self, branch_id: str) -> Branch | None:
        return self._branches.get(branch_id)

    def canon(self, channel_id: str) -> Branch | None:
        branch_id = self._canon.get(channel_id)
        return self._branches.get(branch_id) if branch_id else None

    def set_canon(self, branch_id: str) -> None:
        branch = self._branches[branch_id]
        self._canon[branch.channel_id] = branch.id

    def commit(self, branch_id: str, act_id: str) -> None:
        branch = self._branches[branch_id]
        parent = self._get_parent(act_id)
        if parent != branch.tip_act_id:
            raise ValueError("这一幕不是从当前线的最新一幕接下去的，无法定稿")
        branch.tip_act_id = act_id

    def lineage(self, act_id: str) -> list[str]:
        chain: list[str] = []
        cursor: str | None = act_id
        while cursor is not None:
            chain.append(cursor)
            cursor = self._get_parent(cursor)
        chain.reverse()
        return chain

    def cherry_pick_fact(self, fact_id: str, to_branch_id: str) -> Fact:
        if self._wikipedia is None:
            raise RuntimeError("timeline 未注入 wikipedia")
        fact = self._wikipedia.get_fact(fact_id)
        if fact is None:
            raise KeyError(fact_id)
        branch = self._branches[to_branch_id]
        picked = fact.model_copy(update={"id": new_id(), "born_act_id": branch.tip_act_id})
        self._wikipedia.add_fact(picked)
        return picked
