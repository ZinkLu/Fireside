"""诊断聚合（09-insight.md §4.3 / §4.6）：衰减、悬置、死设定、开放冲突计数、桌外信号。

只有计数、幕号、引用与引文（INV-8）。桌外分类是唯一可能的模型调用：一批一次、按事件 id 缓存；
分类器不可用时保持可读（``ooc_unclassified`` 给计数）。只读路径调用（不加 ``@transaction``：模型调用不得在写事务内）；
分类结果经独立缓存（``cache``）自己的短事务写回。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from fireside_channel.domain.model import Channel, Event
from fireside_ioc import BaseService
from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.clock import Clock
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, BranchId, ChannelId, ConflictId
from fireside_timeline.domain.ports import ActRepository, BranchRepository

from fireside_insight.application.cache_keys import ooc_key
from fireside_insight.application.common import Thresholds, thresholds
from fireside_insight.config import InsightConfig
from fireside_insight.domain.compare import DepthCount
from fireside_insight.domain.ooc import OocSignal, OocTag
from fireside_insight.domain.ports import ConflictReads, DerivedCache, OocClassifier, OocLabel
from fireside_insight.domain.references import Suspension

if TYPE_CHECKING:
    from fireside_insight.application.common import InsightCommonService
    from fireside_insight.application.compare import CompareService
    from fireside_insight.application.dead_facts import DeadFactsService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class DecayEntry:
    fork_act_id: ActId | None
    fork_depth: int
    branch_id: BranchId
    other_branch_id: BranchId
    per_depth_diff: tuple[DepthCount, ...] = ()


@dataclass(frozen=True, kw_only=True)
class OpenConflicts:
    count: int = 0
    conflict_ids: tuple[ConflictId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Diagnostics:
    channel_id: ChannelId
    branch_id: BranchId
    tip_act_id: ActId | None
    computed_at: datetime
    decay: tuple[DecayEntry, ...] = ()
    suspensions: tuple[Suspension, ...] = ()
    dead_facts: tuple[Suspension, ...] = ()
    dead_facts_excluded: int = 0
    open_conflicts: OpenConflicts = OpenConflicts()
    ooc_signals: tuple[OocSignal, ...] = ()
    ooc_unclassified: int = 0
    thresholds: Thresholds
    note: str | None = None


def _as_tag(value: str | None) -> OocTag | None:
    if value == "stuck" or value == "bored" or value == "confused" or value == "meta":
        return value
    return None


class DiagnosticsService(BaseService):
    """诊断聚合。"""

    common: InsightCommonService
    compare_service: CompareService
    dead_facts_service: DeadFactsService
    acts: ActRepository
    branches: BranchRepository
    conflicts: ConflictReads
    clock: Clock

    async def ooc_signals(
        self,
        channel: Channel,
        events: Sequence[Event],
        *,
        classifier: OocClassifier | None,
        config: InsightConfig,
        cache: DerivedCache | None,
        attribution: ModelAttribution | None = None,
    ) -> tuple[tuple[OocSignal, ...], int]:
        """读权限矩阵字段 ``ooc_channel``（INV-3：不看预设名）。"""
        if not channel.permissions.ooc_channel:
            return (), 0
        ooc = [e for e in events if e.sub_channel_kind == "ooc" and e.kind == "ooc"]
        if not ooc:
            return (), 0
        version = (classifier.version if classifier is not None else None) or config.ooc_classifier_version
        tags: dict[str, OocTag] = {}
        todo: list[Event] = []
        for e in ooc:
            cached = _as_tag(await self.common.cache_get(cache, ooc_key(e.id, version)))
            if cached is not None:
                tags[e.id] = cached
            else:
                todo.append(e)
        logger.debug("ooc events=%d cached=%d to_classify=%d", len(ooc), len(tags), len(todo))
        if todo and classifier is not None:
            if write_transaction.get():
                # 模型调用不得在写事务内（网关也会拒绝）：保持可读，不分类
                logger.warning(
                    "ooc classification skipped inside a write transaction; %d event(s) unclassified", len(todo)
                )
            else:
                wanted = {e.id for e in todo}
                results: list[OocLabel] = []
                try:
                    results = [
                        OocLabel(*r)
                        for r in await classifier.classify(
                            todo,
                            attribution=attribution
                            or ModelAttribution(world_id=channel.world_id, channel_id=channel.id),
                        )
                    ]
                except Exception:  # noqa: BLE001 - 分类器不可用时保持 GET 可用
                    logger.warning(
                        "ooc classifier unavailable; %d event(s) left unclassified", len(todo), exc_info=True
                    )
                for label in results:
                    tag = _as_tag(label.tag)
                    if label.event_id in wanted and tag is not None:
                        tags[label.event_id] = tag
                        await self.common.cache_put(cache, ooc_key(label.event_id, version), tag, None)
                    else:
                        logger.warning(
                            "ooc classifier returned unusable label event=%s tag=%r; dropped", label.event_id, label.tag
                        )
                logger.info("ooc classified batch=%d accepted=%d", len(todo), sum(1 for e in todo if e.id in tags))
        signals = tuple(OocSignal(event_id=e.id, tag=tags[e.id], quote=e.content.text) for e in ooc if e.id in tags)
        return signals, len(ooc) - len(signals)

    async def diagnostics(
        self,
        channel_id: ChannelId,
        branch_id: BranchId,
        *,
        ooc_classifier: OocClassifier | None = None,
        config: InsightConfig | None = None,
        cache: DerivedCache | None = None,
    ) -> Diagnostics:
        cfg = config or InsightConfig()
        ch = await self.common.get_channel(channel_id)
        b = await self.branches.get(branch_id)
        if b is None or b.channel_id != channel_id:
            raise NotFound("branch", branch_id)
        th = thresholds(ch, cfg)
        now = self.clock.now()
        logger.info("diagnostics channel=%s branch=%s", channel_id, branch_id)
        if not b.tip_act_id:
            return Diagnostics(
                channel_id=ch.id,
                branch_id=b.id,
                tip_act_id=None,
                computed_at=now,
                thresholds=th,
                note="这条线还没有定稿的幕",
            )
        lineage = list(await self.acts.lineage(b.tip_act_id))
        ids = [a.id for a in lineage]

        decay: list[DecayEntry] = []
        for other in sorted(await self.branches.by_channel(ch.id), key=lambda x: x.id):
            if other.id == b.id or not other.tip_act_id:
                continue
            other_ids = await self.acts.lineage_ids(other.tip_act_id)
            fork_depth = 0
            for x, y in zip(ids, other_ids, strict=False):
                if x != y:
                    break
                fork_depth += 1
            fork_id = ids[fork_depth - 1] if fork_depth else None
            if fork_id in (b.tip_act_id, other.tip_act_id):
                logger.debug("diagnostics: branch %s is an ancestor/descendant of %s; no decay", other.id, b.id)
                continue  # 祖先关系不是分岔
            comp = await self.compare_service.compare(ch.id, b.id, other.id, config=cfg, cache=cache)
            decay.append(
                DecayEntry(
                    fork_act_id=comp.fork_act_id,
                    fork_depth=comp.fork_depth,
                    branch_id=b.id,
                    other_branch_id=other.id,
                    per_depth_diff=comp.per_depth_diff,
                )
            )

        wf = await self.common.load_world_facts(ch.world_id, ch.id)
        events = await self.common.events_by_act(ids)
        susp = await self.dead_facts_service.suspensions_on(
            ch.world_id, ch.id, lineage, wf, threshold=th.suspension, events=events
        )
        dead, excluded = await self.dead_facts_service.dead_facts_on(
            ch.world_id, ch.id, lineage, wf, threshold=th.dead_fact, events=events
        )
        conflict_ids = tuple(await self.conflicts.open_for_lineage(ch.id, ids))
        flat = [e for a in ids for e in events.get(a, ())]
        signals, unclassified = await self.ooc_signals(
            ch,
            flat,
            classifier=ooc_classifier,
            config=cfg,
            cache=cache,
            attribution=ModelAttribution(world_id=ch.world_id, channel_id=ch.id, branch_id=b.id),
        )
        notes: list[str] = []
        if excluded:
            notes.append(f"{excluded}条出生于其他线的设定不计入死设定")
        out = Diagnostics(
            channel_id=ch.id,
            branch_id=b.id,
            tip_act_id=b.tip_act_id,
            computed_at=now,
            decay=tuple(decay),
            suspensions=tuple(susp),
            dead_facts=tuple(dead),
            dead_facts_excluded=excluded,
            open_conflicts=OpenConflicts(count=len(conflict_ids), conflict_ids=conflict_ids),
            ooc_signals=signals,
            ooc_unclassified=unclassified,
            thresholds=th,
            note="；".join(notes) or None,
        )
        logger.info(
            "diagnostics done branch=%s decay=%d suspensions=%d dead=%d conflicts=%d ooc=%d/%d",
            b.id,
            len(decay),
            len(susp),
            len(dead),
            len(conflict_ids),
            len(signals),
            len(signals) + unclassified,
        )
        return out
