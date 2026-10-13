"""幕的生命周期（07-rehearsal.md §3.3 / §4.1 / §4.7 / §4.8）：开幕、改草稿、旁白、重推、弃稿、定稿。

用例不自己开事务；定稿是一个 UoW 内的跨上下文编排。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from fireside_channel.domain.model import Author, Channel, Content, Event
from fireside_channel.domain.ports import ActionClassifier, ChannelRepository, SeatRepository
from fireside_channel.domain.rules import ACTION_PHRASES, CUE_WORDS
from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict
from fireside_curation.domain.ports import CandidateRepository, ConflictRepository
from fireside_insight.domain.reminder import Reminder
from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import ActId, BranchId, ChannelId, SeatId
from fireside_timeline.domain.model import Act, Branch, Scene
from fireside_timeline.domain.ports import ParallelLimitPolicy
from fireside_world.domain.ports import FactReferenceRepository

from fireside_rehearsal.application.preconditions import Capabilities
from fireside_rehearsal.domain.model import ActRecord, Direction, Placeholder, Run
from fireside_rehearsal.domain.ports import ActRecordRepository, ActReminders, RunRepository
from fireside_rehearsal.domain.rules import default_plan, empty_summary, looks_like_dialogue

if TYPE_CHECKING:
    from fireside_channel.application.events import ChannelEventService
    from fireside_curation.application.materialize import MaterializeService
    from fireside_timeline.application.service import TimelineService

    from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
    from fireside_rehearsal.application.preconditions import PreconditionService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class DirectionInput:
    text: str
    granularity: str = "intent"
    placeholders: tuple[Placeholder, ...] = ()
    axis: str | None = None


@dataclass(frozen=True, kw_only=True)
class ActDetail:
    act: Act
    record: ActRecord
    runs: list[Run] = field(default_factory=list)
    candidates: list[FactCandidate] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    reminders: list[Reminder] = field(default_factory=list)
    capabilities: Capabilities = field(default_factory=dict)


def build_direction(d: DirectionInput, direction_kind: str) -> Direction:
    if not d.text.strip():
        raise ValidationError("方向不能为空")
    if d.granularity not in ("intent", "scene"):
        raise ValidationError("方向粒度只能是简单方向或具体场景")
    return Direction(
        text=d.text.strip(),
        granularity=d.granularity,  # type: ignore[arg-type]
        kind=direction_kind,  # type: ignore[arg-type]
        placeholders=tuple(d.placeholders),
        axis=d.axis,  # type: ignore[arg-type]
        looks_like_dialogue=looks_like_dialogue(d.text),
    )


class ActService(BaseService):
    """幕的生命周期用例。"""

    channels: ChannelRepository
    seats: SeatRepository
    act_records: ActRecordRepository
    runs: RunRepository
    candidates: CandidateRepository
    conflicts: ConflictRepository
    reminders: ActReminders
    fact_refs: FactReferenceRepository
    timeline_service: TimelineService
    channel_event_service: ChannelEventService
    materialize_service: MaterializeService
    precondition_service: PreconditionService
    cast_provider: RepoCastProvider
    entity_probe: RepoEntityProbe

    async def _channel_of(self, act: Act) -> Channel:
        c = await self.channels.get(act.channel_id)
        if c is None:
            raise NotFound("channel", act.channel_id)
        return c

    async def _validate_present(self, channel_id: ChannelId, present: Sequence[SeatId]) -> tuple[SeatId, ...]:
        present = tuple(dict.fromkeys(present))
        if not present:
            raise ValidationError("这一幕至少要有一个人在场")
        seats = {s.id: s for s in await self.seats.by_channel(channel_id)}
        for sid in present:
            s = seats.get(sid)
            if s is None or s.role != "character":
                raise ValidationError("在场的必须是本剧本的角色席位", {"seat_id": sid})
        return present

    async def ensure_record(self, act_id: ActId) -> ActRecord:
        """整理草稿（D-014 / D-034）的 ActRecord 可能尚未创建：即时创建（空总结、在场沿用父幕）。"""
        rec = await self.act_records.get(act_id)
        if rec is not None:
            return rec
        act = await self.timeline_service.get_act(act_id)
        present: tuple[SeatId, ...] = ()
        if act.parent_act_id:
            present = tuple(await self.act_records.present_seat_ids(act.parent_act_id) or ())
        rec = ActRecord(act_id=act_id, kind="tidy", present_seat_ids=present, summary=empty_summary())
        if act.status == "draft":
            await self.act_records.save(rec)
            logger.info("tidy act record created act=%s present=%d", act_id, len(present))
        return rec

    async def open_act(
        self,
        *,
        branch_id: BranchId,
        direction: DirectionInput,
        present_seat_ids: Sequence[SeatId],
        title: str | None = None,
        scene: Scene | None = None,
        is_key_act: bool = False,
        force: bool = False,
        policy: ParallelLimitPolicy | None = None,
    ) -> tuple[Act, ActRecord]:
        branch = await self.timeline_service.get_branch(branch_id)
        channel = await self.channels.get(branch.channel_id)
        if channel is None:
            raise NotFound("channel", branch.channel_id)
        present = await self._validate_present(channel.id, present_seat_ids)
        d = build_direction(direction, channel.permissions.direction_kind)
        act = await self.timeline_service.open_draft(branch_id, title=title, scene=scene, force=force, policy=policy)
        rec = ActRecord(
            act_id=act.id,
            kind="rehearsal",
            direction=d,
            present_seat_ids=present,
            plan=default_plan(present, rounds=channel.settings.rounds_default),
            is_key_act=is_key_act,
        )
        await self.act_records.save(rec)
        logger.info(
            "act opened act=%s branch=%s present=%d key=%s dialogue_hint=%s",
            act.id,
            branch_id,
            len(present),
            is_key_act,
            d.looks_like_dialogue,
        )
        return act, rec

    async def update_draft(
        self,
        act_id: ActId,
        *,
        direction: DirectionInput | None = None,
        present_seat_ids: Sequence[SeatId] | None = None,
        title: str | None = None,
        scene: Scene | None = None,
        is_key_act: bool | None = None,
    ) -> ActRecord:
        act = await self.timeline_service.get_act(act_id)
        rec = await self.ensure_record(act_id)
        if act.status != "draft":
            # 命门标记是 ActRecord 上唯一定稿后可变的字段
            if direction is not None or present_seat_ids is not None or title is not None or scene is not None:
                raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿，只能切换关键幕标记")
            if is_key_act is not None:
                await self.act_records.set_key_act(act_id, is_key_act)
                logger.info("key act toggled on committed act=%s value=%s", act_id, is_key_act)
                return replace(rec, is_key_act=is_key_act)
            return rec
        channel = await self._channel_of(act)
        if direction is not None:
            d = build_direction(direction, channel.permissions.direction_kind)
            rec = replace(
                rec, direction=replace(d, hints=rec.direction.hints if rec.direction else ()), kind="rehearsal"
            )
        if present_seat_ids is not None:
            present = await self._validate_present(channel.id, present_seat_ids)
            rec = replace(
                rec, present_seat_ids=present, plan=default_plan(present, rounds=channel.settings.rounds_default)
            )
        if is_key_act is not None:
            rec = replace(rec, is_key_act=is_key_act)
        if title is not None or scene is not None:
            await self.timeline_service.update_draft_meta(act_id, title=title, scene=scene)
        await self.act_records.save(rec)
        logger.info("draft updated act=%s", act_id)
        return rec

    async def append_direction_hint(self, act_id: ActId, text: str) -> ActRecord:
        """提醒"这幕用它"：把提醒文本作为提示附到方向（作者侧，不进角色上下文）。"""
        rec = await self.ensure_record(act_id)
        act = await self.timeline_service.get_act(act_id)
        if act.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
        d = rec.direction or Direction(
            text="",
            kind=(await self._channel_of(act)).permissions.direction_kind,
        )
        if text not in d.hints:
            d = replace(d, hints=(*d.hints, text))
        rec = replace(rec, direction=d)
        await self.act_records.save(rec)
        logger.info("direction hint appended act=%s", act_id)
        return rec

    async def act_detail(self, act_id: ActId) -> ActDetail:
        act = await self.timeline_service.get_act(act_id)
        rec = await self.ensure_record(act_id)
        return ActDetail(
            act=act,
            record=rec,
            runs=list(await self.runs.for_act(act_id)),
            candidates=list(await self.candidates.list_for_act(act_id)),
            conflicts=list(await self.conflicts.list_for_act(act_id)),
            reminders=list(await self.reminders.list_for_act(act_id, None)),
            capabilities=await self.precondition_service.capabilities(act_id),
        )

    async def narrate(self, act_id: ActId, text: str) -> Event:
        """驱动席旁白；有活动 run 时事件带其 run_id（回滚一致，T-REH-21）。"""
        act = await self.timeline_service.get_act(act_id)
        if act.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
        active = await self.runs.active_for_act(act_id)
        e = await self.channel_event_service.append_event(
            self.cast_provider,
            channel_id=act.channel_id,
            act_id=act_id,
            kind="narration",
            author=Author.driver(),
            content=Content(text=text),
            run_id=active.id if active else None,
        )
        logger.info("driver narration act=%s run=%s", act_id, active.id if active else None)
        return e

    async def redo(self, act_id: ActId) -> ActRecord:
        """删除本幕全部事件、子 channel、总结、候选、冲突、事后提醒；保留方向、在场、picked fact、runs 与账本。"""
        act = await self.timeline_service.get_act(act_id)
        if act.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
        if await self.runs.active_for_branch(act.branch_id) is not None:
            raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演")
        await self.materialize_service.clear_act_decisions(act_id, keep_picked=True)
        await self.channel_event_service.purge_draft(self.cast_provider, act_id)
        await self._clear_post_reminders(act_id)
        await self.fact_refs.delete_for_act(act_id)
        rec = await self.ensure_record(act_id)
        rec = replace(rec, summary=None if rec.kind == "rehearsal" else rec.summary)
        await self.act_records.save(rec)
        logger.info("act redone act=%s", act_id)
        return rec

    async def _clear_post_reminders(self, act_id: ActId, *, timing: Literal["pre", "post"] | None = "post") -> None:
        """redo 只删事后提醒（事前提醒的处置保留）；弃稿删全部。"""
        await self.reminders.delete_for_act(act_id, timing)

    async def discard_draft(self, act_id: ActId) -> Act:
        act = await self.timeline_service.get_act(act_id)
        if act.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "只有草稿可以弃掉")
        if await self.runs.active_for_branch(act.branch_id) is not None:
            raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演")
        await self.materialize_service.clear_act_decisions(act_id, keep_picked=False)
        await self.channel_event_service.purge_draft(self.cast_provider, act_id)
        await self._clear_post_reminders(act_id, timing=None)
        await self.fact_refs.delete_for_act(act_id)
        out = await self.timeline_service.discard(act_id)
        logger.info("draft discarded act=%s (records and ledger kept)", act_id)
        return out

    async def commit_act(
        self,
        act_id: ActId,
        *,
        classifier: ActionClassifier | None = None,
        phrases: Sequence[str] | None = None,
        cues: Sequence[str] | None = None,
    ) -> Act:
        """一个 UoW：前置 → 关子 channel（降级摘要）→ 物化候选 → 引用落表 → 树前移（07-rehearsal.md §4.7）。"""
        await self.timeline_service.commit_check(act_id)
        rec = await self.ensure_record(act_id)
        await self.precondition_service.require(act_id, "commit")
        await self.channel_event_service.close_all_open_sub_channels(
            self.cast_provider,
            self.entity_probe,
            act_id,
            classifier=classifier,
            phrases=phrases or ACTION_PHRASES,
            cues=cues or CUE_WORDS,
        )
        await self.materialize_service.materialize_adopted(act_id)
        if rec.summary:
            for fid in rec.summary.facts_invoked:
                await self.fact_refs.add(fid, act_id, "summary")
        act = await self.timeline_service.commit_apply(act_id)
        logger.info("act committed (orchestrated) act=%s", act_id)
        return act

    async def redraft(
        self, act_id: ActId, *, name: str | None = None, force: bool = False, policy: ParallelLimitPolicy | None = None
    ) -> tuple[Branch, Act, ActRecord]:
        """回到这里换一条路：timeline 开新分支与草稿，rehearsal 预填原幕方向与在场。"""
        src = await self.act_records.get(act_id)
        branch, draft = await self.timeline_service.redraft(act_id, name=name, force=force, policy=policy)
        channel = await self._channel_of(draft)
        rec = ActRecord(
            act_id=draft.id,
            kind="rehearsal",
            direction=replace(src.direction, hints=()) if src and src.direction else None,
            present_seat_ids=src.present_seat_ids if src else (),
            plan=default_plan(src.present_seat_ids if src else (), rounds=channel.settings.rounds_default),
            is_key_act=src.is_key_act if src else False,
        )
        await self.act_records.save(rec)
        logger.info("redraft act=%s → branch=%s draft=%s", act_id, branch.id, draft.id)
        return branch, draft, rec
