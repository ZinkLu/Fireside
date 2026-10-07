"""血统 / 分岔点 / 子树纯函数（04-timeline.md §4.1）。输入为内存中的 act 映射。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from fireside_kernel.ids import ActId, BranchId

from fireside_timeline.domain.model import Act, Branch


def lineage(acts: Mapping[ActId, Act], act_id: ActId) -> list[Act]:
    out: list[Act] = []
    cur: Act | None = acts[act_id]
    while cur is not None:
        out.append(cur)
        cur = acts.get(cur.parent_act_id) if cur.parent_act_id else None
    return out[::-1]


def fork_point(acts: Mapping[ActId, Act], a: ActId, b: ActId) -> Act | None:
    x, y = acts[a], acts[b]
    while x.depth > y.depth:
        x = acts[x.parent_act_id]  # type: ignore[index]
    while y.depth > x.depth:
        y = acts[y.parent_act_id]  # type: ignore[index]
    while x.id != y.id:
        if x.parent_act_id is None or y.parent_act_id is None:
            return None
        x, y = acts[x.parent_act_id], acts[y.parent_act_id]
    return x


def subtree(acts: Mapping[ActId, Act], act_id: ActId) -> list[Act]:
    children: dict[ActId, list[Act]] = {}
    for a in acts.values():
        if a.parent_act_id and a.status != "discarded":
            children.setdefault(a.parent_act_id, []).append(a)
    out: list[Act] = []
    stack = list(children.get(act_id, []))
    while stack:
        a = stack.pop()
        out.append(a)
        stack.extend(children.get(a.id, []))
    return sorted(out, key=lambda x: (x.depth, x.id))


def _act_problems(acts: Mapping[ActId, Act]) -> list[str]:
    problems: list[str] = []
    for a in acts.values():
        parent = acts.get(a.parent_act_id) if a.parent_act_id else None
        if a.status == "committed" and parent is not None and parent.status != "committed":
            problems.append(f"committed act {a.id} has non-committed parent")
        expected = 1 if parent is None else parent.depth + 1
        if a.depth != expected:
            problems.append(f"act {a.id} depth {a.depth} != {expected}")
        if a.status == "discarded" and any(x.parent_act_id == a.id for x in acts.values()):
            problems.append(f"discarded act {a.id} has children")
    return problems


def _branch_problems(acts: Mapping[ActId, Act], branches: Sequence[Branch]) -> list[str]:
    problems: list[str] = []
    drafts_seen: set[str] = set()
    for b in branches:
        if b.draft_act_id:
            d = acts.get(b.draft_act_id)
            if d is None or d.status != "draft" or d.parent_act_id != b.tip_act_id or d.branch_id != b.id:
                problems.append(f"branch {b.id} draft pointer invalid")
            if b.draft_act_id in drafts_seen:
                problems.append(f"draft {b.draft_act_id} shared by branches")
            drafts_seen.add(b.draft_act_id)
        if b.tip_act_id:
            t = acts.get(b.tip_act_id)
            if t is None or t.status != "committed":
                problems.append(f"branch {b.id} tip not committed")
    return problems


def check_invariants(
    acts: Mapping[ActId, Act], branches: Sequence[Branch], canon_branch_id: BranchId | None
) -> list[str]:
    """§2.1 七条结构不变量；返回违反项说明（空 = 全部成立）。测试与 debug 断言用。"""
    problems = _act_problems(acts) + _branch_problems(acts, branches)
    if canon_branch_id and canon_branch_id not in {b.id for b in branches}:
        problems.append("canon branch not in channel")
    return problems
