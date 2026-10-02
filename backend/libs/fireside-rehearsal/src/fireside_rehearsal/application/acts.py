"""幕的生命周期（07-rehearsal.md §3.3 / §4.1 / §4.7 / §4.8）：开幕、改草稿、旁白、重推、弃稿、定稿。

全部以 ``repos`` 为第一参数，不自己开事务；定稿是一个 UoW 内的跨上下文编排。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import fireside_curation as cur
from fireside_channel.application import events as ch_events
from fireside_channel.domain.model import Author, Content
from fireside_channel.domain.ports import ActionClassifier
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_timeline.application import service as tl
from fireside_timeline.domain.model import Scene
from fireside_timeline.domain.ports import ParallelLimitPolicy

from fireside_rehearsal.application import preconditions
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction, Placeholder, Run
from fireside_rehearsal.domain.rules import default_plan, empty_summary, looks_like_dialogue

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class DirectionInput:
    text: str
    granularity: str = "intent"
    placeholders: tuple[Placeholder, ...] = ()
    axis: str | None = None


@dataclass(frozen=True, kw_only=True)
class ActDetail:
    act: Any
    record: ActRecord
    runs: list[Run] = field(default_factory=list)
    candidates: list[Any] = field(default_factory=list)
    conflicts: list[Any] = field(default_factory=list)
    reminders: list[Any] = field(default_factory=list)
    capabilities: dict[str, Any] = field(default_factory=dict)


async def _channel_of(repos: Any, act: Any) -> Any:
    c = await repos.channels.get(act.channel_id)
    if c is None:
        raise NotFound("channel", act.channel_id)
    return c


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


async def _validate_present(repos: Any, channel_id: str, present: Sequence[str]) -> tuple[str, ...]:
    present = tuple(dict.fromkeys(present))
    if not present:
        raise ValidationError("这一幕至少要有一个人在场")
    seats = {s.id: s for s in await repos.seats.by_channel(channel_id)}
    for sid in present:
        s = seats.get(sid)
        if s is None or s.role != "character":
            raise ValidationError("在场的必须是本剧本的角色席位", {"seat_id": sid})
    return present


async def ensure_record(repos: Any, act_id: str) -> ActRecord:
    """整理草稿（D-014 / D-034）的 ActRecord 可能尚未创建：即时创建（空总结、在场沿用父幕）。"""
    rec = await repos.act_records.get(act_id)
    if rec is not None:
        return rec
    act = await tl.get_act(repos, act_id)
    present: tuple[str, ...] = ()
    if act.parent_act_id:
        present = tuple(await repos.act_records.present_seat_ids(act.parent_act_id) or ())
    rec = ActRecord(act_id=act_id, kind="tidy", present_seat_ids=present, summary=empty_summary())
    if act.status == "draft":
        await repos.act_records.save(rec)
        logger.info("tidy act record created act=%s present=%d", act_id, len(present))
    return rec


async def open_act(
    repos: Any,
    *,
    branch_id: str,
    direction: DirectionInput,
    present_seat_ids: Sequence[str],
    title: str | None = None,
    scene: Scene | None = None,
    is_key_act: bool = False,
    force: bool = False,
    policy: ParallelLimitPolicy | None = None,
) -> tuple[Any, ActRecord]:
    branch = await tl.get_branch(repos, branch_id)
    channel = await repos.channels.get(branch.channel_id)
    if channel is None:
        raise NotFound("channel", branch.channel_id)
    present = await _validate_present(repos, channel.id, present_seat_ids)
    d = build_direction(direction, channel.permissions.direction_kind)
    act = await tl.open_draft(repos, branch_id, title=title, scene=scene, force=force, policy=policy)
    rec = ActRecord(
        act_id=act.id,
        kind="rehearsal",
        direction=d,
        present_seat_ids=present,
        plan=default_plan(present, rounds=channel.settings.rounds_default),
        is_key_act=is_key_act,
    )
    await repos.act_records.save(rec)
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
    repos: Any,
    act_id: str,
    *,
    direction: DirectionInput | None = None,
    present_seat_ids: Sequence[str] | None = None,
    title: str | None = None,
    scene: Scene | None = None,
    is_key_act: bool | None = None,
) -> ActRecord:
    act = await tl.get_act(repos, act_id)
    rec = await ensure_record(repos, act_id)
    if act.status != "draft":
        # 命门标记是 ActRecord 上唯一定稿后可变的字段
        if direction is not None or present_seat_ids is not None or title is not None or scene is not None:
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿，只能切换命门标记")
        if is_key_act is not None:
            await repos.act_records.set_key_act(act_id, is_key_act)
            logger.info("key act toggled on committed act=%s value=%s", act_id, is_key_act)
            return replace(rec, is_key_act=is_key_act)
        return rec
    channel = await _channel_of(repos, act)
    if direction is not None:
        d = build_direction(direction, channel.permissions.direction_kind)
        rec = replace(rec, direction=replace(d, hints=rec.direction.hints if rec.direction else ()), kind="rehearsal")
    if present_seat_ids is not None:
        present = await _validate_present(repos, channel.id, present_seat_ids)
        rec = replace(rec, present_seat_ids=present, plan=default_plan(present, rounds=channel.settings.rounds_default))
    if is_key_act is not None:
        rec = replace(rec, is_key_act=is_key_act)
    if title is not None or scene is not None:
        await tl.update_draft_meta(repos, act_id, title=title, scene=scene)
    await repos.act_records.save(rec)
    logger.info("draft updated act=%s", act_id)
    return rec


async def append_direction_hint(repos: Any, act_id: str, text: str) -> ActRecord:
    """提醒"这幕用它"：把提醒文本作为提示附到方向（作者侧，不进角色上下文）。"""
    rec = await ensure_record(repos, act_id)
    act = await tl.get_act(repos, act_id)
    if act.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    d = rec.direction or Direction(text="", kind=(await _channel_of(repos, act)).permissions.direction_kind)
    if text not in d.hints:
        d = replace(d, hints=(*d.hints, text))
    rec = replace(rec, direction=d)
    await repos.act_records.save(rec)
    logger.info("direction hint appended act=%s", act_id)
    return rec


async def act_detail(repos: Any, act_id: str) -> ActDetail:
    act = await tl.get_act(repos, act_id)
    rec = await ensure_record(repos, act_id)
    runs = list(await repos.runs.for_act(act_id))
    candidates = list(await repos.candidates.list_for_act(act_id)) if await _has(repos, "candidates") else []
    conflicts = list(await repos.conflicts.list_for_act(act_id)) if await _has(repos, "conflicts") else []
    reminders = list(await repos.reminders.list_for_act(act_id, None)) if await _has(repos, "reminders") else []
    return ActDetail(
        act=act,
        record=rec,
        runs=runs,
        candidates=candidates,
        conflicts=conflicts,
        reminders=reminders,
        capabilities=await preconditions.capabilities(repos, act_id),
    )


async def _has(repos: Any, name: str) -> bool:
    try:
        getattr(repos, name)
        return True
    except Exception:  # noqa: BLE001 - 仓储模块尚未实现时容忍
        return False


async def narrate(repos: Any, act_id: str, text: str) -> Any:
    """驱动席旁白；有活动 run 时事件带其 run_id（回滚一致，T-REH-21）。"""
    act = await tl.get_act(repos, act_id)
    if act.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    active = await repos.runs.active_for_act(act_id)
    e = await ch_events.append_event(
        repos,
        RepoCastProvider(repos),
        channel_id=act.channel_id,
        act_id=act_id,
        kind="narration",
        author=Author.driver(),
        content=Content(text=text),
        run_id=active.id if active else None,
    )
    logger.info("driver narration act=%s run=%s", act_id, active.id if active else None)
    return e


async def redo(repos: Any, act_id: str) -> ActRecord:
    """删除本幕全部事件、子 channel、总结、候选、冲突、事后提醒；保留方向、在场、picked fact、runs 与账本。"""
    act = await tl.get_act(repos, act_id)
    if act.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    if await repos.runs.active_for_branch(act.branch_id) is not None:
        raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演")
    await cur.clear_act_decisions(repos, act_id, keep_picked=True)
    await ch_events.purge_draft(repos, RepoCastProvider(repos), act_id)
    await _clear_post_reminders(repos, act_id)
    await repos.fact_refs.delete_for_act(act_id)
    rec = await ensure_record(repos, act_id)
    rec = replace(rec, summary=None if rec.kind == "rehearsal" else rec.summary)
    await repos.act_records.save(rec)
    logger.info("act redone act=%s", act_id)
    return rec


async def _clear_post_reminders(repos: Any, act_id: str, *, timing: Literal["pre", "post"] | None = "post") -> None:
    """redo 只删事后提醒（事前提醒的处置保留）；弃稿删全部。"""
    await repos.reminders.delete_for_act(act_id, timing)


async def discard_draft(repos: Any, act_id: str) -> Any:
    act = await tl.get_act(repos, act_id)
    if act.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "只有草稿可以弃掉")
    if await repos.runs.active_for_branch(act.branch_id) is not None:
        raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演")
    await cur.clear_act_decisions(repos, act_id, keep_picked=False)
    await ch_events.purge_draft(repos, RepoCastProvider(repos), act_id)
    await _clear_post_reminders(repos, act_id, timing=None)
    await repos.fact_refs.delete_for_act(act_id)
    out = await tl.discard(repos, act_id)
    logger.info("draft discarded act=%s (records and ledger kept)", act_id)
    return out


async def commit_act(
    repos: Any,
    act_id: str,
    *,
    classifier: ActionClassifier | None = None,
    phrases: Sequence[str] | None = None,
    cues: Sequence[str] | None = None,
) -> Any:
    """一个 UoW：前置 → 关子 channel（降级摘要）→ 物化候选 → 引用落表 → 树前移（07-rehearsal.md §4.7）。"""
    await tl.commit_check(repos, act_id)
    rec = await ensure_record(repos, act_id)
    await preconditions.require(repos, act_id, "commit")
    kwargs: dict[str, Any] = {}
    if phrases:
        kwargs["phrases"] = phrases
    if cues:
        kwargs["cues"] = cues
    await ch_events.close_all_open_sub_channels(
        repos, RepoCastProvider(repos), RepoEntityProbe(repos), act_id, classifier=classifier, **kwargs
    )
    await cur.materialize_adopted(repos, act_id)
    if rec.summary:
        for fid in rec.summary.facts_invoked:
            await repos.fact_refs.add(fid, act_id, "summary")
    act = await tl.commit_apply(repos, act_id)
    logger.info("act committed (orchestrated) act=%s", act_id)
    return act


async def redraft(
    repos: Any, act_id: str, *, name: str | None = None, force: bool = False, policy: ParallelLimitPolicy | None = None
) -> tuple[Any, Any, ActRecord]:
    """回到这里换一条路：timeline 开新分支与草稿，rehearsal 预填原幕方向与在场。"""
    src = await repos.act_records.get(act_id)
    branch, draft = await tl.redraft(repos, act_id, name=name, force=force, policy=policy)
    channel = await repos.channels.get(draft.channel_id)
    rec = ActRecord(
        act_id=draft.id,
        kind="rehearsal",
        direction=replace(src.direction, hints=()) if src and src.direction else None,
        present_seat_ids=src.present_seat_ids if src else (),
        plan=default_plan(src.present_seat_ids if src else (), rounds=channel.settings.rounds_default),
        is_key_act=src.is_key_act if src else False,
    )
    await repos.act_records.save(rec)
    logger.info("redraft act=%s → branch=%s draft=%s", act_id, branch.id, draft.id)
    return branch, draft, rec
