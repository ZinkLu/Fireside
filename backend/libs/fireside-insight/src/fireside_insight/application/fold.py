"""折叠（09-insight.md §4.10，P2）：只有第三步（降级模态）经 ``ModalRewriter``，一批一次。

长任务：server 在只读路径上调用（不加 ``@transaction``：模型调用不得在写事务内），结果经独立缓存写回。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fireside_channel.domain.model import Event
from fireside_ioc import BaseService
from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import ActId, BranchId, ChannelId, FactId
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import ActRepository, BranchRepository

from fireside_insight.application.cache_keys import fold_key
from fireside_insight.application.common import WorldFacts, dump, load
from fireside_insight.application.null_adapters import NullModalRewriter
from fireside_insight.config import InsightConfig
from fireside_insight.domain.fold import (
    Conditional,
    FoldNode,
    FoldResult,
    IncomingCount,
    PathStep,
    PendingAssertion,
    align,
    partial_assertions,
)
from fireside_insight.domain.ports import ActRecordReads, DerivedCache, ModalRewriter
from fireside_insight.domain.state import EquivalenceClass, state_of

if TYPE_CHECKING:
    from fireside_insight.application.common import InsightCommonService
    from fireside_insight.application.compare import CompareService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class _Paths:
    paths: dict[BranchId, list[PathStep]]
    statements: dict[ActId, dict[FactId, str]]  # act_id → {fact_id: statement}
    condition_of: dict[ActId, str | None]


async def _rewrite(
    rw: ModalRewriter, pending: Sequence[PendingAssertion], attribution: ModelAttribution
) -> tuple[list[str], bool]:
    """第三步：降级模态，一批一次。失败 / 条数不符 / 身处写事务时原样输出（``rewritten=False``）。"""
    originals = [p.statement for p in pending]
    if not pending:
        return originals, False
    if write_transaction.get():
        # 模型调用不得在写事务内（网关也会拒绝）
        logger.warning("fold rewrite skipped inside a write transaction; %d assertion(s) kept unchanged", len(pending))
        return originals, False
    cond = " / ".join(dict.fromkeys(p.condition for p in pending))
    try:
        out = list(await rw.to_conditionals(originals, cond, attribution=attribution))
    except Exception:  # noqa: BLE001 - 改写失败时原样输出
        logger.warning("modal rewriter failed; keeping assertions unchanged", exc_info=True)
        return originals, False
    if len(out) != len(pending):
        logger.warning("modal rewriter returned %d item(s) for %d; keeping originals", len(out), len(pending))
        return originals, False
    logger.debug("fold rewrite: %d assertion(s) rewritten=%s", len(out), rw.rewritten)
    return out, rw.rewritten


class FoldService(BaseService):
    """折叠（只有第三步经 ModalRewriter）。"""

    common: InsightCommonService
    compare_service: CompareService
    acts: ActRepository
    branches: BranchRepository
    act_records: ActRecordReads

    async def _condition(self, act_id: ActId, events: Sequence[Event]) -> str | None:
        """分歧条件：TRPG 读裁定结果事件；编剧写法读方向文本。两边都是显式的，不猜。"""
        results = [e.content.text for e in events if e.kind == "adjudication_result"]
        if results:
            return "；".join(results)
        return await self.act_records.direction_text(act_id)

    async def _tips(self, channel_id: ChannelId, branch_ids: Sequence[BranchId]) -> list[ActId]:
        """校验每条线属于该剧本且已有定稿幕，返回各自的 tip（与 ``branch_ids`` 同序）。"""
        tips: list[ActId] = []
        for bid in branch_ids:
            b = await self.branches.get(bid)
            if b is None or b.channel_id != channel_id:
                raise NotFound("branch", bid)
            if not b.tip_act_id:
                raise ValidationError("这条线还没有定稿的幕", {"branch_id": bid})
            tips.append(b.tip_act_id)
        return tips

    async def _paths(
        self,
        channel_id: ChannelId,
        branch_ids: Sequence[BranchId],
        tips: Sequence[ActId],
        wf: WorldFacts,
        eq: EquivalenceClass,
    ) -> _Paths:
        lineages: dict[BranchId, list[Act]] = {}
        for bid, tip in zip(branch_ids, tips, strict=True):
            lineages[bid] = list(await self.acts.lineage(tip))
        all_ids = list(dict.fromkeys(a.id for lin in lineages.values() for a in lin))
        events = await self.common.events_by_act(all_ids)
        out = _Paths(paths={}, statements={}, condition_of={})
        for bid, lin in lineages.items():
            steps: list[PathStep] = []
            for d in range(1, len(lin) + 1):
                prefix = [a.id for a in lin[:d]]
                eff = wf.effective(channel_id, prefix)
                evs = [e for a in prefix for e in events.get(a, ())]
                act = lin[d - 1]
                steps.append(PathStep(act_id=act.id, depth=act.depth, state=state_of(eff, evs, eq), title=act.title))
                out.statements[act.id] = {f.id: f.statement for f in eff}
                if act.id not in out.condition_of:
                    out.condition_of[act.id] = await self._condition(act.id, events.get(act.id, []))
            out.paths[bid] = steps
        logger.debug("fold paths built branches=%d acts=%d", len(lineages), len(all_ids))
        return out

    async def fold(
        self,
        channel_id: ChannelId,
        branch_ids: Sequence[BranchId],
        *,
        rewriter: ModalRewriter | None = None,
        config: InsightConfig | None = None,
        cache: DerivedCache | None = None,
        attribution: ModelAttribution | None = None,
    ) -> FoldResult:
        cfg = config or InsightConfig()
        ids = list(dict.fromkeys(branch_ids))
        if len(ids) < 2:
            raise ValidationError("折叠至少需要两条线", {"branch_ids": list(branch_ids)})
        ch = await self.common.get_channel(channel_id)
        tips = await self._tips(ch.id, ids)
        logger.info("fold channel=%s branches=%s", ch.id, ids)
        wf = await self.common.load_world_facts(ch.world_id, ch.id)
        key = fold_key(ch.id, tips, wf.revision, cfg)
        raw = await self.common.cache_get(cache, key)
        if raw is not None:
            hit = load(FoldResult, raw)
            if hit is not None:
                logger.info("fold cache hit key=%s", key)
                return hit

        logger.debug("fold cache miss key=%s", key)
        eq = await self.compare_service.equivalence_for(wf, cfg)
        built = await self._paths(ch.id, ids, tips, wf, eq)
        alignment = align(built.paths, threshold=cfg.fold_align_threshold, condition_of=built.condition_of)
        pending = partial_assertions(alignment, built.statements, built.condition_of)
        rewritten, did_rewrite = await _rewrite(
            rewriter or NullModalRewriter(),
            pending,
            attribution or ModelAttribution(world_id=ch.world_id, channel_id=ch.id),
        )
        by_node: dict[str, list[Conditional]] = {}
        for p, text in zip(pending, rewritten, strict=True):
            by_node.setdefault(p.node_id, []).append(
                Conditional(text=text, rewritten=did_rewrite, fact_ids=(p.fact_id,))
            )
        nodes = tuple(
            FoldNode(
                id=n.id, label=n.label, frequency=n.frequency, acts=n.acts, conditionals=tuple(by_node.get(n.id, ()))
            )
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
        await self.common.cache_put(cache, key, dump(FoldResult, result), None)
        logger.info(
            "fold done channel=%s nodes=%d edges=%d single_path=%d conditionals=%d",
            ch.id,
            len(nodes),
            len(alignment.edges),
            len(result.single_path_nodes),
            len(pending),
        )
        return result
