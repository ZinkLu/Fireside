"""对照 ``Compare(channel, a, b)``（09-insight.md §4.2）。

**零模型调用**的结构性保证：本模块不 import、不接收任何模型端口；嵌入合并只读已缓存的向量。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import BranchId, ChannelId, EntityId
from fireside_kernel.text import act_no_zh, sha256_hex
from fireside_timeline.domain.model import Act, Branch
from fireside_timeline.domain.ports import ActRepository, BranchRepository
from fireside_world.domain.model import Fact

from fireside_insight.application.cache_keys import compare_key
from fireside_insight.application.common import EventsByAct, WorldFacts, dump, load
from fireside_insight.config import InsightConfig
from fireside_insight.domain.compare import (
    BranchHead,
    Comparison,
    decay_series,
    exclusive_events,
    fates,
    terminal_diffs,
)
from fireside_insight.domain.ports import DerivedCache, EmbeddingCacheReads, EntityReads
from fireside_insight.domain.state import (
    EquivalenceClass,
    StateKey,
    default_equivalence,
    fact_key,
    merge_equivalence,
    state_of,
)

if TYPE_CHECKING:
    from fireside_insight.application.common import InsightCommonService

logger = logging.getLogger(__name__)


def _head(b: Branch, lineage: Sequence[Act]) -> BranchHead:
    if b.tip_act_id is None:
        raise ValidationError("这条线还没有定稿的幕", {"branch_id": b.id})
    return BranchHead(branch_id=b.id, name=b.name, tip_act_id=b.tip_act_id, depth=len(lineage))


def _states(
    channel_id: ChannelId,
    lin: Sequence[Act],
    depths: Sequence[int],
    wf: WorldFacts,
    events: EventsByAct,
    eq: EquivalenceClass,
) -> dict[int, frozenset[StateKey]]:
    ids = [a.id for a in lin]
    out: dict[int, frozenset[StateKey]] = {}
    for d in sorted(set(depths)):
        prefix = ids[:d]
        evs = [e for a in prefix for e in events.get(a, ())]
        out[d] = state_of(wf.effective(channel_id, prefix), evs, eq)
    return out


class CompareService(BaseService):
    """对照（0 次模型调用）。"""

    common: InsightCommonService
    acts: ActRepository
    branches: BranchRepository
    entities: EntityReads
    embedding_cache: EmbeddingCacheReads

    async def _branch(self, branch_id: BranchId, channel_id: ChannelId) -> Branch:
        b = await self.branches.get(branch_id)
        if b is None:
            raise NotFound("branch", branch_id)
        if b.channel_id != channel_id:
            raise ValidationError("这条线不属于这部剧本", {"branch_id": branch_id})
        if not b.tip_act_id:
            raise ValidationError("这条线还没有定稿的幕", {"branch_id": branch_id})
        return b

    async def equivalence_for(self, wf: WorldFacts, config: InsightConfig) -> EquivalenceClass:
        """缺省按规范化语句哈希；开启嵌入合并时只读**已缓存**的嵌入，缺失即回退哈希（绝不发起嵌入计算）。"""
        model = config.embedding_model
        if not (config.embedding_merge and model):
            return default_equivalence
        stmts = sorted({f.statement for f in wf.facts if f.structured is None})
        if not stmts:
            return default_equivalence
        hashes = {sha256_hex(s): s for s in stmts}
        try:
            # llm 的嵌入缓存：键 (sha256(text), model)；只读，缺失即缺失
            got = await self.embedding_cache.get_many([(h, model) for h in hashes])
        except Exception:  # noqa: BLE001 - 缓存读取不可用时回退哈希
            logger.warning("embedding cache unavailable; statement equivalence falls back to hashes", exc_info=True)
            return default_equivalence
        vectors = {hashes[h]: list(v) for (h, _m), v in got.items() if h in hashes}
        classes = merge_equivalence(stmts, vectors, config.embedding_merge_threshold)
        logger.debug("embedding merge: statements=%d cached_vectors=%d", len(stmts), len(vectors))

        def eq(f: Fact) -> str:
            return classes.get(f.statement) or default_equivalence(f)

        return eq

    async def compute_comparison(
        self, channel_id: ChannelId, a: Branch, b: Branch, wf: WorldFacts, config: InsightConfig
    ) -> Comparison:
        ch = await self.common.get_channel(channel_id)
        if a.tip_act_id is None or b.tip_act_id is None:
            raise ValidationError("对比的两条故事线都需要已有定稿幕")
        la = list(await self.acts.lineage(a.tip_act_id))
        lb = list(await self.acts.lineage(b.tip_act_id))
        fork_depth = 0
        for x, y in zip(la, lb, strict=False):
            if x.id != y.id:
                break
            fork_depth += 1
        fork_act = la[fork_depth - 1].id if fork_depth else None
        common = min(len(la), len(lb))
        depths = list(range(fork_depth + 1, common + 1))
        notes: list[str] = []
        span = config.compare_max_depth_span
        if len(depths) > span:
            depths = depths[-span:]
            notes.append(f"只逐幕清点了最近{span}幕")
        if not depths:
            notes.append("两条线尚未各推一幕，暂无逐幕清点")
        if len(la) != len(lb):
            notes.append(f"另一条推到{act_no_zh(max(len(la), len(lb)))}后可继续逐幕对照")

        ids = [x.id for x in la] + [y.id for y in lb if y.id not in {x.id for x in la}]
        events = await self.common.events_by_act(ids)
        eq = await self.equivalence_for(wf, config)
        sa = _states(ch.id, la, [*depths, len(la)], wf, events, eq)
        sb = _states(ch.id, lb, [*depths, len(lb)], wf, events, eq)
        per_depth = decay_series(sa, sb, depths)

        fa = wf.effective(ch.id, [x.id for x in la])
        fb = wf.effective(ch.id, [y.id for y in lb])
        table = await self.common.name_table(ch.world_id)

        def entity_of(f: Fact) -> EntityId | None:
            if f.structured is not None:
                return f.structured.subject
            found = sorted(table.find(f.statement))
            return found[0] if found else None

        terminal = terminal_diffs(fa, fb, eq=eq, entity_of=entity_of)
        kb = {fact_key(f, eq) for f in fb}
        ka = {fact_key(f, eq) for f in fa}
        plain = sum(1 for f in fa if f.structured is None and fact_key(f, eq) not in kb)
        plain += sum(1 for f in fb if f.structured is None and fact_key(f, eq) not in ka)
        if plain:
            notes.append(f"{plain}条设定按原文比较")
        depth_of = {x.id: x.depth for x in [*la, *lb]}
        excl = exclusive_events(
            branch_a=a.id,
            branch_b=b.id,
            events_a=[e for x in la[fork_depth:] for e in events.get(x.id, ())],
            events_b=[e for y in lb[fork_depth:] for e in events.get(y.id, ())],
            depth_of=depth_of,
            facts_a=fa,
            facts_b=fb,
        )
        chars = [e.id for e in await self.entities.list(ch.world_id, kind="character", include_archived=True)]
        fate = fates(sa[len(la)], sb[len(lb)], chars)
        result = Comparison(
            channel_id=ch.id,
            fork_act_id=fork_act,
            fork_depth=fork_depth,
            a=_head(a, la),
            b=_head(b, lb),
            per_depth_diff=per_depth,
            terminal_diffs=terminal,
            exclusive_events=excl,
            fates=fate,
            note="；".join(notes) or None,
        )
        logger.info(
            "compare computed channel=%s a=%s b=%s fork_depth=%d depths=%d terminal=%d exclusive=%d fates=%d",
            ch.id,
            a.id,
            b.id,
            fork_depth,
            len(per_depth),
            len(terminal),
            len(excl),
            len(fate),
        )
        return result

    async def compare(
        self,
        channel_id: ChannelId,
        a: BranchId,
        b: BranchId,
        *,
        config: InsightConfig | None = None,
        cache: DerivedCache | None = None,
    ) -> Comparison:
        """``GET /channels/{id}/compare?a=&b=``。0 次模型调用；按 (tips, 世界修订号) 缓存。"""
        cfg = config or InsightConfig()
        logger.info("compare channel=%s a=%s b=%s", channel_id, a, b)
        if a == b:
            raise ValidationError("请选两条不同的故事线来对比", {"a": a, "b": b})
        ch = await self.common.get_channel(channel_id)
        ba = await self._branch(a, channel_id)
        bb = await self._branch(b, channel_id)
        wf = await self.common.load_world_facts(ch.world_id, ch.id)
        key = compare_key(ch.id, ba.tip_act_id or "", bb.tip_act_id or "", wf.revision, cfg)
        raw = await self.common.cache_get(cache, key)
        if raw is not None:
            hit = load(Comparison, raw)
            if hit is not None:
                logger.info("compare cache hit key=%s", key)
                return replace(hit, a=replace(hit.a, name=ba.name), b=replace(hit.b, name=bb.name))
        logger.debug("compare cache miss key=%s", key)
        result = await self.compute_comparison(ch.id, ba, bb, wf, cfg)
        await self.common.cache_put(cache, key, dump(Comparison, result), ba.tip_act_id)
        return result
