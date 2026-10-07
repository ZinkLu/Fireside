"""事前 / 事后提醒与提醒状态（09-insight.md §4.7 / §4.8）。零模型调用；本模块不持有任何模型端口。

读 rehearsal / curation 的数据只经仓储方法：``act_records.present_seat_ids`` / ``act_records.direction_text`` /
``candidates.list_for_act`` / ``annotations.open_threads``。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from fireside_channel.domain.ports import SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.events import EventCollector, ReminderRaised
from fireside_kernel.ids import ActId, AnnotationId, ChannelId, EntityId, FactId, ReminderId, new_reminder_id
from fireside_kernel.text import cn_number
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import ActRepository, BranchRepository
from fireside_world.domain.model import Entity, Fact

from fireside_insight.application.common import thresholds
from fireside_insight.config import InsightConfig
from fireside_insight.domain.ports import (
    ActRecordReads,
    AnnotationReads,
    CandidateReads,
    EntityReads,
    ReminderRepository,
)
from fireside_insight.domain.predicates import POSSESSION, RELATION
from fireside_insight.domain.references import event_mentions, text_mentions
from fireside_insight.domain.reminder import Reminder, ReminderKind, ReminderStatus, ReminderTiming, dedup_key
from fireside_insight.domain.templates import co_presence_text, render, where_text

if TYPE_CHECKING:
    from fireside_insight.application.common import InsightCommonService
    from fireside_insight.application.dead_facts import DeadFactsService

logger = logging.getLogger(__name__)


class _Where:
    """出生处文案（"第七幕" / "第七幕（另一条线）" / "世界设定"），请求内复用。"""

    def __init__(self, acts: ActRepository, branches: BranchRepository, lineage: Sequence[Act]) -> None:
        self._acts = acts
        self._branches = branches
        self._depth = {a.id: a.depth for a in lineage}
        self._other: dict[str, str] = {}

    async def of_fact(self, f: Fact) -> str:
        if not f.born_act_id:
            return where_text(None)
        if f.born_act_id in self._depth:
            return where_text(self._depth[f.born_act_id])
        if f.born_act_id in self._other:
            return self._other[f.born_act_id]
        other = await self._acts.get(f.born_act_id)
        if other is None:
            text = where_text(None)
        else:
            b = await self._branches.get(other.branch_id)
            text = where_text(other.depth, line_name=b.name if b else None)
        self._other[f.born_act_id] = text
        return text

    def born_depth(self, f: Fact) -> int:
        return self._depth.get(f.born_act_id, 0) if f.born_act_id else 0


class ReminderService(BaseService):
    """事前 / 事后提醒与提醒状态（零模型调用）。"""

    common: InsightCommonService
    dead_facts_service: DeadFactsService
    acts: ActRepository
    branches: BranchRepository
    seats: SeatRepository
    entities: EntityReads
    act_records: ActRecordReads
    annotations: AnnotationReads
    candidates: CandidateReads
    reminders: ReminderRepository
    clock: Clock
    collector: EventCollector

    async def _act(self, act_id: ActId) -> Act:
        a = await self.acts.get(act_id)
        if a is None:
            raise NotFound("act", act_id)
        return a

    async def _store(
        self, act: Act, channel_id: ChannelId, timing: ReminderTiming, items: list[Reminder]
    ) -> list[Reminder]:
        unique: dict[str, Reminder] = {}
        for r in items:
            unique.setdefault(r.dedup_key, r)
        items = list(unique.values())
        stored = list(await self.reminders.upsert_by_key(items)) if items else []
        await self.reminders.delete_unshown_not_in(act.id, timing, [r.dedup_key for r in items])
        fresh = {r.id for r in items}
        for r in stored:
            if r.id in fresh:
                self.collector.collect(ReminderRaised(channel_id=channel_id, act_id=act.id, reminder_id=r.id))
        logger.info(
            "reminders %s act=%s total=%d new=%d", timing, act.id, len(stored), sum(1 for r in stored if r.id in fresh)
        )
        return stored

    def _new(
        self,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        timing: ReminderTiming,
        kind: ReminderKind,
        text: str,
        fact_ids: Sequence[FactId] = (),
        entity_ids: Sequence[EntityId] = (),
        annotation_id: AnnotationId | None = None,
    ) -> Reminder:
        return Reminder(
            id=new_reminder_id(),
            channel_id=channel_id,
            act_id=act_id,
            timing=timing,
            kind=kind,
            text=text,
            fact_ids=tuple(fact_ids),
            entity_ids=tuple(entity_ids),
            annotation_id=annotation_id,
            created_at=self.clock.now(),
        )

    async def pre_act_reminders(self, act_id: ActId, *, config: InsightConfig | None = None) -> list[Reminder]:
        """开草稿后（或改在场 / 方向后重算）：同场关系、悬置物件、未收线头。保留已忽略 / 已用的状态。"""
        cfg = config or InsightConfig()
        act = await self._act(act_id)
        ch = await self.common.get_channel(act.channel_id)
        logger.info("pre-act reminders act=%s channel=%s", act_id, ch.id)
        lineage = list(await self.acts.lineage(act_id))
        ids = [a.id for a in lineage]
        depth = {a.id: a.depth for a in lineage}
        where = _Where(self.acts, self.branches, lineage)
        ents: dict[EntityId, Entity] = {e.id: e for e in await self.entities.list(ch.world_id, include_archived=True)}

        def active(eid: EntityId | None) -> bool:
            e = ents.get(eid) if eid else None
            return bool(e and e.status == "active")

        present_ids = list(await self.act_records.present_seat_ids(act_id) or [])
        present = {s.entity_id for s in await self.seats.by_ids(present_ids) if s.role == "character" and s.entity_id}
        table = await self.common.name_table(ch.world_id)
        direction = await self.act_records.direction_text(act_id) or ""
        in_direction = table.find(direction)
        pool = present | in_direction
        wf = await self.common.load_world_facts(ch.world_id, ch.id)
        facts = wf.effective(ch.id, ids)
        susp_th = thresholds(ch, cfg).suspension
        logger.debug(
            "pre-act inputs act=%s present=%d named_in_direction=%d facts=%d",
            act_id,
            len(present),
            len(in_direction),
            len(facts),
        )
        items: list[Reminder] = []

        # (a) 同场关系：两端都是实体、谓词 ∈ RELATION、{主, 宾} ⊆ 在场 ∪ 方向提及，且至少一端在场
        for f in facts:
            t = f.structured
            if t is None or t.predicate not in RELATION or not t.object_entity:
                continue
            s, o = t.subject, t.object_entity
            if s == o or not ({s, o} <= pool) or not ({s, o} & present) or not (active(s) and active(o)):
                continue
            text = co_presence_text(t.predicate, ents[s].name, ents[o].name, t.qualifier, await where.of_fact(f))
            items.append(
                self._new(
                    channel_id=ch.id,
                    act_id=act_id,
                    timing="pre",
                    kind="co_presence_relation",
                    text=text,
                    fact_ids=[f.id],
                    entity_ids=sorted({s, o}),
                )
            )

        # (b) 悬置物件：在场者 owns/holds 的物件实体，悬置幕数 ≥ 阈值
        susp = {
            s.subject_id: s
            for s in await self.dead_facts_service.suspensions_on(
                ch.world_id, ch.id, lineage, wf, threshold=susp_th, tip_depth=act.depth
            )
        }
        for f in facts:
            t = f.structured
            if t is None or t.predicate not in POSSESSION or t.subject not in present or not t.object_entity:
                continue
            item = ents.get(t.object_entity)
            if item is None or item.kind != "item" or not active(item.id) or item.id not in susp:
                continue
            sp = susp[item.id]
            text = render(
                "suspended_item",
                "text",
                owner=ents[t.subject].name,
                item=item.name,
                where=where_text(sp.introduced_depth),
                n=cn_number(sp.suspended_for),
            )
            items.append(
                self._new(
                    channel_id=ch.id,
                    act_id=act_id,
                    timing="pre",
                    kind="suspended_item",
                    text=text,
                    fact_ids=[f.id],
                    entity_ids=sorted({t.subject, item.id}),
                )
            )

        # (c) 未收线头：本血统上的开放线头批注
        for a in await self.annotations.open_threads(ch.id):
            if a.act_id not in depth:
                continue
            text = render("open_thread", "text", where=where_text(depth[a.act_id]), text=a.text)
            items.append(
                self._new(
                    channel_id=ch.id, act_id=act_id, timing="pre", kind="open_thread", text=text, annotation_id=a.id
                )
            )

        return await self._store(act, ch.id, "pre", items)

    async def post_act_reminders(self, act_id: ActId, *, config: InsightConfig | None = None) -> list[Reminder]:
        """总结之后：本幕提及（事件 + 候选）的实体若到上一幕为止已悬置 ≥ 阈值，提示与它相关的最早设定。"""
        cfg = config or InsightConfig()
        act = await self._act(act_id)
        ch = await self.common.get_channel(act.channel_id)
        logger.info("post-act reminders act=%s channel=%s", act_id, ch.id)
        lineage = list(await self.acts.lineage(act_id))
        parent_lineage = lineage[:-1]
        if not parent_lineage:
            logger.debug("post-act reminders: act %s is a root; nothing to recall", act_id)
            return await self._store(act, ch.id, "post", [])
        table = await self.common.name_table(ch.world_id)
        mentioned: set[EntityId] = set()
        for e in (await self.common.events_by_act([act_id])).get(act_id, []):
            mentioned |= event_mentions(e, table)
        for c in await self.candidates.list_for_act(act_id):
            mentioned |= text_mentions(c.statement, c.structured, table)
        ents: dict[EntityId, Entity] = {e.id: e for e in await self.entities.list(ch.world_id, include_archived=True)}
        wf = await self.common.load_world_facts(ch.world_id, ch.id)
        susp_th = thresholds(ch, cfg).suspension
        susp = {
            s.subject_id: s
            for s in await self.dead_facts_service.suspensions_on(
                ch.world_id, ch.id, parent_lineage, wf, threshold=susp_th
            )
        }
        facts = wf.effective(ch.id, [a.id for a in lineage])
        where = _Where(self.acts, self.branches, lineage)
        logger.debug("post-act inputs act=%s mentioned=%d suspended=%d", act_id, len(mentioned), len(susp))
        items: list[Reminder] = []
        for eid in sorted(mentioned):
            sp = susp.get(eid)
            ent = ents.get(eid)
            if sp is None or ent is None or ent.status != "active":
                continue
            related = [f for f in facts if f.structured and eid in (f.structured.subject, f.structured.object_entity)]
            n = cn_number(sp.suspended_for)
            if related:
                f = min(related, key=lambda x: (where.born_depth(x), x.id))
                text = render(
                    "related_history", "text", name=ent.name, where=await where.of_fact(f), statement=f.statement, n=n
                )
                items.append(
                    self._new(
                        channel_id=ch.id,
                        act_id=act_id,
                        timing="post",
                        kind="related_history",
                        text=text,
                        fact_ids=[f.id],
                        entity_ids=[eid],
                    )
                )
            else:
                text = render(
                    "related_history", "no_fact", name=ent.name, where=where_text(sp.last_referenced_depth), n=n
                )
                items.append(
                    self._new(
                        channel_id=ch.id,
                        act_id=act_id,
                        timing="post",
                        kind="related_history",
                        text=text,
                        entity_ids=[eid],
                    )
                )
        return await self._store(act, ch.id, "post", items)

    async def _transition(self, reminder_id: ReminderId, target: ReminderStatus) -> Reminder:
        r = await self.reminders.get(reminder_id)
        if r is None:
            raise NotFound("reminder", reminder_id)
        if r.status == target:
            logger.debug("reminder %s already %s", reminder_id, target)
            return r
        if r.status != "shown":
            logger.info("reminder %s transition %s → %s refused", reminder_id, r.status, target)
            raise ValidationError("这条提醒已经处理过了", {"status": r.status})
        r = replace(r, status=target)
        await self.reminders.save(r)
        logger.info("reminder %s → %s", reminder_id, target)
        return r

    async def dismiss_reminder(self, reminder_id: ReminderId) -> Reminder:
        return await self._transition(reminder_id, "dismissed")

    async def use_reminder(self, reminder_id: ReminderId) -> Reminder:
        """状态改为已用；把文本附到方向上由 server 编排 rehearsal 完成。"""
        return await self._transition(reminder_id, "used")

    async def list_reminders(self, act_id: ActId, timing: ReminderTiming | None = None) -> list[Reminder]:
        out = list(await self.reminders.list_for_act(act_id, timing))
        logger.debug("reminders listed act=%s timing=%s → %d", act_id, timing, len(out))
        return out


__all__ = ["ReminderService", "dedup_key"]
