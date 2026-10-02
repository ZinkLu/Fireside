"""折叠（09-insight.md §4.10，P2）：只有第三步（降级模态）经 ``ModalRewriter``，一批一次。

长任务：server 在只读 UoW 中调用（模型调用不得在写事务内），结果写入观测缓存。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from fireside_kernel.errors import NotFound, ValidationError

from fireside_insight.application.cache_keys import fold_key
from fireside_insight.application.common import (
    cache_get,
    cache_put,
    dump,
    events_by_act,
    get_channel,
    load,
    load_world_facts,
)
from fireside_insight.application.compare import equivalence_for
from fireside_insight.application.null_adapters import NullModalRewriter
from fireside_insight.config import InsightConfig
from fireside_insight.domain.fold import (
    Conditional,
    FoldNode,
    FoldResult,
    IncomingCount,
    PathStep,
    align,
    partial_assertions,
)
from fireside_insight.domain.ports import DerivedCache, ModalRewriter
from fireside_insight.domain.state import state_of

logger = logging.getLogger(__name__)


def _condition(uow: Any, act_id: str, events: Sequence[Any]) -> str | None:
    """分歧条件：TRPG 读裁定结果事件；编剧写法读方向文本。两边都是显式的，不猜。"""
    results = [e.content.text for e in events if e.kind == "adjudication_result"]
    if results:
        return "；".join(results)
    return uow.act_records.direction_text(act_id)


def fold(
    uow: Any,
    channel_id: str,
    branch_ids: Sequence[str],
    *,
    rewriter: ModalRewriter | None = None,
    config: InsightConfig | None = None,
    cache: DerivedCache | None = None,
) -> FoldResult:
    cfg = config or InsightConfig()
    ids = list(dict.fromkeys(branch_ids))
    if len(ids) < 2:
        raise ValidationError("折叠至少需要两条线", {"branch_ids": list(branch_ids)})
    ch = get_channel(uow, channel_id)
    branches = []
    for bid in ids:
        b = uow.branches.get(bid)
        if b is None or b.channel_id != ch.id:
            raise NotFound("branch", bid)
        if not b.tip_act_id:
            raise ValidationError("这条线还没有定稿的幕", {"branch_id": bid})
        branches.append(b)
    logger.info("fold channel=%s branches=%s", ch.id, ids)
    wf = load_world_facts(uow, ch.world_id, ch.id)
    key = fold_key(ch.id, [b.tip_act_id for b in branches], wf.revision, cfg)
    raw = cache_get(uow, cache, key)
    if raw is not None:
        hit = load(FoldResult, raw)
        if hit is not None:
            logger.info("fold cache hit key=%s", key)
            return hit

    eq = equivalence_for(uow, wf, cfg)
    lineages = {b.id: list(uow.acts.lineage(b.tip_act_id)) for b in branches}
    all_ids = list(dict.fromkeys(a.id for lin in lineages.values() for a in lin))
    events = events_by_act(uow, all_ids)
    paths: dict[str, list[PathStep]] = {}
    statements: dict[str, dict[str, str]] = {}
    condition_of: dict[str, str | None] = {}
    for bid, lin in lineages.items():
        steps = []
        for d in range(1, len(lin) + 1):
            prefix = [a.id for a in lin[:d]]
            eff = wf.effective(ch.id, prefix)
            evs = [e for a in prefix for e in events.get(a, ())]
            act = lin[d - 1]
            steps.append(PathStep(act_id=act.id, depth=act.depth, state=state_of(eff, evs, eq), title=act.title))
            statements[act.id] = {f.id: f.statement for f in eff}
            if act.id not in condition_of:
                condition_of[act.id] = _condition(uow, act.id, events.get(act.id, ()))
        paths[bid] = steps
    alignment = align(paths, threshold=cfg.fold_align_threshold, condition_of=condition_of)
    pending = partial_assertions(alignment, statements, condition_of)

    rw: ModalRewriter = rewriter or NullModalRewriter()
    rewritten: list[str] = [p.statement for p in pending]
    did_rewrite = False
    if pending:
        cond = " / ".join(dict.fromkeys(p.condition for p in pending))
        try:
            out = list(rw.to_conditionals([p.statement for p in pending], cond))  # 一批一次
            if len(out) == len(pending):
                rewritten = [str(x) for x in out]
                did_rewrite = bool(getattr(rw, "rewritten", True))
            else:
                logger.warning("modal rewriter returned %d item(s) for %d; keeping originals", len(out), len(pending))
        except Exception:  # noqa: BLE001 - 改写失败时原样输出
            logger.warning("modal rewriter failed; keeping assertions unchanged", exc_info=True)
    by_node: dict[str, list[Conditional]] = {}
    for p, text in zip(pending, rewritten, strict=True):
        by_node.setdefault(p.node_id, []).append(Conditional(text=text, rewritten=did_rewrite, fact_ids=(p.fact_id,)))
    nodes = tuple(
        FoldNode(id=n.id, label=n.label, frequency=n.frequency, acts=n.acts, conditionals=tuple(by_node.get(n.id, ())))
        for n in alignment.nodes
    )
    incoming: dict[str, int] = {n.id: 0 for n in nodes}
    for e in alignment.edges:
        incoming[e.to_node] = incoming.get(e.to_node, 0) + 1
    result = FoldResult(
        channel_id=ch.id,
        branch_ids=tuple(ids),
        nodes=nodes,
        edges=alignment.edges,
        single_path_nodes=tuple(n.id for n in nodes if n.frequency == 1),
        incoming_edge_counts=tuple(IncomingCount(node_id=k, count=v) for k, v in incoming.items()),
    )
    cache_put(uow, cache, key, dump(FoldResult, result), None)
    logger.info(
        "fold done channel=%s nodes=%d edges=%d single_path=%d conditionals=%d",
        ch.id,
        len(nodes),
        len(alignment.edges),
        len(result.single_path_nodes),
        len(pending),
    )
    return result
