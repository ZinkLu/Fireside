"""折叠（09-insight.md §4.10，P2）：对齐 → 分歧条件 → 降级模态。前两步是纯函数；第三步经 ``ModalRewriter``。

输出只有频次、幕引用、条件原文与计数（INV-8）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fireside_kernel.ids import ActId, BranchId, ChannelId, FactId
from fireside_kernel.text import act_no_zh

from fireside_insight.domain.state import StateKey, jaccard


@dataclass(frozen=True, kw_only=True)
class FoldAct:
    branch_id: BranchId
    act_id: ActId
    depth: int


@dataclass(frozen=True, kw_only=True)
class Conditional:
    text: str
    rewritten: bool
    fact_ids: tuple[FactId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class FoldNode:
    id: str
    label: str
    frequency: int
    acts: tuple[FoldAct, ...]
    conditionals: tuple[Conditional, ...] = ()


@dataclass(frozen=True, kw_only=True)
class FoldEdge:
    from_node: str
    to_node: str
    frequency: int
    condition: str | None = None


@dataclass(frozen=True, kw_only=True)
class IncomingCount:
    node_id: str
    count: int


@dataclass(frozen=True, kw_only=True)
class FoldResult:
    channel_id: ChannelId
    branch_ids: tuple[BranchId, ...]
    nodes: tuple[FoldNode, ...] = ()
    edges: tuple[FoldEdge, ...] = ()
    single_path_nodes: tuple[str, ...] = ()
    incoming_edge_counts: tuple[IncomingCount, ...] = ()
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class PathStep:
    act_id: ActId
    depth: int
    state: frozenset[StateKey]
    title: str | None = None


@dataclass(frozen=True, kw_only=True)
class PendingAssertion:
    node_id: str
    fact_id: FactId
    statement: str
    condition: str


@dataclass(frozen=True, kw_only=True)
class Alignment:
    nodes: tuple[FoldNode, ...]
    edges: tuple[FoldEdge, ...]
    paths: Mapping[BranchId, tuple[str, ...]]  # branch → 节点序列
    entry_act: Mapping[tuple[BranchId, str], ActId]  # (branch, node) → 该分支进入该节点的最早幕


_Item = tuple[BranchId, PathStep]


def _clusters(items: Sequence[_Item], threshold: float) -> list[list[int]]:
    """单链聚类（并查集）：同一幕必同簇；Jaccard ≥ 阈值的幕连边。按 (最浅深度, 最小幕 id) 排序。"""
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[max(ri, rj)] = min(ri, rj)

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            si, sj = items[i][1], items[j][1]
            if si.act_id == sj.act_id or jaccard(si.state, sj.state) >= threshold:
                union(i, j)

    clusters: dict[int, list[int]] = {}
    for i in range(len(items)):
        clusters.setdefault(find(i), []).append(i)
    return sorted(
        clusters.values(), key=lambda idx: (min(items[i][1].depth for i in idx), min(items[i][1].act_id for i in idx))
    )


def _build_nodes(items: Sequence[_Item], ordered: Sequence[Sequence[int]]) -> tuple[list[FoldNode], dict[int, str]]:
    node_of: dict[int, str] = {}
    nodes: list[FoldNode] = []
    for n, idx in enumerate(ordered):
        nid = f"node_{n + 1}"
        for i in idx:
            node_of[i] = nid
        members: dict[tuple[BranchId, ActId], FoldAct] = {}
        for i in idx:
            b, s = items[i]
            members.setdefault((b, s.act_id), FoldAct(branch_id=b, act_id=s.act_id, depth=s.depth))
        first = min((items[i][1] for i in idx), key=lambda s: (s.depth, s.act_id))
        label = first.title or act_no_zh(first.depth)
        branches = {items[i][0] for i in idx}
        nodes.append(
            FoldNode(
                id=nid,
                label=label,
                frequency=len(branches),
                acts=tuple(sorted(members.values(), key=lambda a: (a.depth, a.branch_id, a.act_id))),
            )
        )
    return nodes, node_of


def _branch_sequences(
    paths: Mapping[BranchId, Sequence[PathStep]], node_of: Mapping[int, str]
) -> tuple[dict[BranchId, tuple[str, ...]], dict[tuple[BranchId, str], ActId]]:
    """每个分支走过的节点序列（相邻同节点合并）及各节点的最早进入幕。"""
    seqs: dict[BranchId, tuple[str, ...]] = {}
    entry: dict[tuple[BranchId, str], ActId] = {}
    i = 0
    for b in sorted(paths):
        seq: list[str] = []
        for s in paths[b]:
            nid = node_of[i]
            i += 1
            if not seq or seq[-1] != nid:
                seq.append(nid)
                entry.setdefault((b, nid), s.act_id)
        seqs[b] = tuple(seq)
    return seqs, entry


def _build_edges(
    seqs: Mapping[BranchId, tuple[str, ...]],
    entry: Mapping[tuple[BranchId, str], ActId],
    condition_of: Mapping[ActId, str | None],
) -> tuple[FoldEdge, ...]:
    edge_branches: dict[tuple[str, str], set[BranchId]] = {}
    edge_conditions: dict[tuple[str, str], list[str]] = {}
    for b, bseq in seqs.items():
        for x, y in zip(bseq, bseq[1:], strict=False):
            edge_branches.setdefault((x, y), set()).add(b)
            cond = condition_of.get(entry[(b, y)])
            if cond:
                lst = edge_conditions.setdefault((x, y), [])
                if cond not in lst:
                    lst.append(cond)
    return tuple(
        FoldEdge(
            from_node=x, to_node=y, frequency=len(bs), condition=" / ".join(edge_conditions.get((x, y), [])) or None
        )
        for (x, y), bs in sorted(edge_branches.items())
    )


def align(
    paths: Mapping[BranchId, Sequence[PathStep]], *, threshold: float, condition_of: Mapping[ActId, str | None]
) -> Alignment:
    """单链聚类：同一幕必同簇；Jaccard ≥ 阈值的幕连边。簇 = 共同节点；同一分支同一簇取最早幕。"""
    items: list[_Item] = [(b, s) for b in sorted(paths) for s in paths[b]]
    nodes, node_of = _build_nodes(items, _clusters(items, threshold))
    seqs, entry = _branch_sequences(paths, node_of)
    edges = _build_edges(seqs, entry, condition_of)
    return Alignment(nodes=tuple(nodes), edges=edges, paths=seqs, entry_act=entry)


def partial_assertions(
    alignment: Alignment, statements_of: Mapping[ActId, Mapping[FactId, str]], condition_of: Mapping[ActId, str | None]
) -> list[PendingAssertion]:
    """节点内只在部分分支成立的设定断言（statements_of: act_id → {fact_id: statement}）。"""
    out: list[PendingAssertion] = []
    for node in alignment.nodes:
        if node.frequency < 2:
            continue
        per_branch: dict[BranchId, dict[FactId, str]] = {}
        for a in node.acts:
            per_branch.setdefault(a.branch_id, {}).update(statements_of.get(a.act_id, {}))
        all_ids = {fid for values in per_branch.values() for fid in values}
        for fid in sorted(all_ids):
            holders = sorted(b for b, v in per_branch.items() if fid in v)
            if len(holders) == len(per_branch):
                continue
            stmt = per_branch[holders[0]][fid]
            conds = [
                condition_of.get(aid) for b in holders if (aid := alignment.entry_act.get((b, node.id))) is not None
            ]
            cond = " / ".join(dict.fromkeys(c for c in conds if c)) or "在部分走向里"
            out.append(PendingAssertion(node_id=node.id, fact_id=fid, statement=stmt, condition=cond))
    return out
