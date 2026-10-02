"""诊断聚合（09-insight.md §4.3 / §4.6）：衰减、悬置、死设定、开放冲突计数、桌外信号。

只有计数、幕号、引用与引文（INV-8）。桌外分类是唯一可能的模型调用：一批一次、按事件 id 缓存；
分类器不可用时保持可读（``ooc_unclassified`` 给计数）。请在只读 UoW 中调用（模型调用不得在写事务内）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fireside_channel.domain.model import Channel, Event
from fireside_kernel.errors import NotFound

from fireside_insight.application.cache_keys import ooc_key
from fireside_insight.application.common import (
    cache_get,
    cache_put,
    events_by_act,
    get_channel,
    load_world_facts,
    thresholds,
)
from fireside_insight.application.compare import compare
from fireside_insight.application.dead_facts import dead_facts_on, suspensions_on
from fireside_insight.config import InsightConfig
from fireside_insight.domain.compare import DepthCount
from fireside_insight.domain.ooc import OOC_TAGS, OocSignal
from fireside_insight.domain.ports import DerivedCache, OocClassifier
from fireside_insight.domain.references import Suspension

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class DecayEntry:
    fork_act_id: str | None
    fork_depth: int
    branch_id: str
    other_branch_id: str
    per_depth_diff: tuple[DepthCount, ...] = ()


@dataclass(frozen=True, kw_only=True)
class OpenConflicts:
    count: int = 0
    conflict_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Thresholds:
    suspension: int
    dead_fact: int


@dataclass(frozen=True, kw_only=True)
class Diagnostics:
    channel_id: str
    branch_id: str
    tip_act_id: str | None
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


def ooc_signals(
    uow: Any,
    channel: Channel,
    events: Sequence[Event],
    *,
    classifier: OocClassifier | None,
    config: InsightConfig,
    cache: DerivedCache | None,
) -> tuple[tuple[OocSignal, ...], int]:
    """读权限矩阵字段 ``ooc_channel``（INV-3：不看预设名）。"""
    if not channel.permissions.ooc_channel:
        return (), 0
    ooc = [e for e in events if e.sub_channel_kind == "ooc" and e.kind == "ooc"]
    if not ooc:
        return (), 0
    version = (
        getattr(classifier, "version", None) if classifier is not None else None
    ) or config.ooc_classifier_version
    tags: dict[str, str] = {}
    todo: list[Event] = []
    for e in ooc:
        cached = cache_get(uow, cache, ooc_key(e.id, version))
        if cached in OOC_TAGS:
            tags[e.id] = cached  # type: ignore[assignment]
        else:
            todo.append(e)
    if todo and classifier is not None:
        wanted = {e.id for e in todo}
        try:
            results = list(classifier.classify(todo))
        except Exception:  # noqa: BLE001 - 分类器不可用时保持 GET 可用
            logger.warning("ooc classifier unavailable; %d event(s) left unclassified", len(todo), exc_info=True)
            results = []
        for eid, tag in results:
            if eid in wanted and tag in OOC_TAGS:
                tags[eid] = tag
                cache_put(uow, cache, ooc_key(eid, version), tag, None)
            else:
                logger.warning("ooc classifier returned unusable label event=%s tag=%r; dropped", eid, tag)
        logger.info("ooc classified batch=%d accepted=%d", len(todo), sum(1 for e in todo if e.id in tags))
    signals = tuple(
        OocSignal(event_id=e.id, tag=tags[e.id], quote=e.content.text)  # type: ignore[arg-type]
        for e in ooc
        if e.id in tags
    )
    return signals, len(ooc) - len(signals)


def diagnostics(
    uow: Any,
    channel_id: str,
    branch_id: str,
    *,
    ooc_classifier: OocClassifier | None = None,
    config: InsightConfig | None = None,
    cache: DerivedCache | None = None,
) -> Diagnostics:
    cfg = config or InsightConfig()
    ch = get_channel(uow, channel_id)
    b = uow.branches.get(branch_id)
    if b is None or b.channel_id != channel_id:
        raise NotFound("branch", branch_id)
    susp_th, dead_th = thresholds(ch, cfg)
    th = Thresholds(suspension=susp_th, dead_fact=dead_th)
    now = uow.clock.now()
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
    lineage = list(uow.acts.lineage(b.tip_act_id))
    ids = [a.id for a in lineage]

    decay: list[DecayEntry] = []
    for other in sorted(uow.branches.by_channel(ch.id), key=lambda x: x.id):
        if other.id == b.id or not other.tip_act_id:
            continue
        other_ids = uow.acts.lineage_ids(other.tip_act_id)
        fork_depth = 0
        for x, y in zip(ids, other_ids, strict=False):
            if x != y:
                break
            fork_depth += 1
        fork_id = ids[fork_depth - 1] if fork_depth else None
        if fork_id in (b.tip_act_id, other.tip_act_id):
            continue  # 祖先关系不是分岔
        comp = compare(uow, ch.id, b.id, other.id, config=cfg, cache=cache)
        decay.append(
            DecayEntry(
                fork_act_id=comp.fork_act_id,
                fork_depth=comp.fork_depth,
                branch_id=b.id,
                other_branch_id=other.id,
                per_depth_diff=comp.per_depth_diff,
            )
        )

    wf = load_world_facts(uow, ch.world_id, ch.id)
    events = events_by_act(uow, ids)
    susp = suspensions_on(uow, ch.world_id, ch.id, lineage, wf, threshold=susp_th, events=events)
    dead, excluded = dead_facts_on(uow, ch.world_id, ch.id, lineage, wf, threshold=dead_th, events=events)
    conflict_ids = tuple(uow.conflicts.open_for_lineage(ch.id, ids))
    flat = [e for a in ids for e in events.get(a, ())]
    signals, unclassified = ooc_signals(uow, ch, flat, classifier=ooc_classifier, config=cfg, cache=cache)
    notes = []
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
