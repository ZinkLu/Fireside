"""写事件、开 / 关子 channel、回滚与清空（05-channel.md §4.3–4.6）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace

from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import EventAppended, SubChannelClosed, SubChannelOpened
from fireside_kernel.ids import new_event_id, new_sub_channel_id
from fireside_kernel.triple import validate_triple_shape

from fireside_channel.domain.model import ActCast, Author, Content, Event, SubChannel
from fireside_channel.domain.permissions.presets import allows
from fireside_channel.domain.ports import ActCastProvider, ActionClassifier, ChannelUow, EntityProbe
from fireside_channel.domain.rules import (
    ACTION_PHRASES,
    ALLOWED,
    CUE_WORDS,
    audience,
    render_degraded_summary,
    safe_index,
)

logger = logging.getLogger(__name__)


def _draft_cast(cast_provider: ActCastProvider, act_id: str) -> ActCast:
    cast = cast_provider.cast(act_id)
    if not cast.is_draft:
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿，不能再写")
    return cast


def append_event(
    uow: ChannelUow,
    cast_provider: ActCastProvider,
    *,
    channel_id: str,
    act_id: str,
    kind: str,
    author: Author,
    content: Content,
    sub_channel_id: str | None = None,
    run_id: str | None = None,
) -> Event:
    """幕内全序 seq、受众快照、kind × scope × author × 矩阵四重校验（§4.3）。"""
    cast = _draft_cast(cast_provider, act_id)
    c = uow.channels.get(channel_id)
    if c is None:
        raise NotFound("channel", channel_id)
    m = c.permissions
    sub = None
    if sub_channel_id:
        sub = uow.sub_channels.get(sub_channel_id)
        if sub is None or sub.act_id != act_id:
            raise NotFound("sub_channel", sub_channel_id)
        if sub.status != "open":
            raise ValidationError("这段私下场次已经结束")
    scope = sub.kind if sub else "main"
    if (kind, scope, author.kind) not in ALLOWED:
        raise ValidationError("这类内容不能写在这里", {"kind": kind, "scope": scope, "author": author.kind})
    if kind == "narration" and scope == "main" and author.kind == "driver" and not m.narrator:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "旁白没有开")
    if kind == "direction_note" and not m.director_channel:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "这种写法没有幕前指令")
    if kind.startswith("adjudication") and not m.adjudication:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "这种写法没有裁定")
    if kind == "ooc" and not m.ooc_channel:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "这种写法没有桌外")
    driver = uow.seats.driver_seat(channel_id)
    if author.kind == "seat":
        if scope == "main" and author.seat_id not in cast.present_seat_ids:
            raise ValidationError(
                "这个席位不在本幕场上", {"seat_id": author.seat_id, "present": sorted(cast.present_seat_ids)}
            )
        if sub is not None and author.seat_id not in sub.member_seat_ids:
            raise ValidationError("这个席位不在这段私下场次里", {"seat_id": author.seat_id})
    if content.structured is not None:
        validate_triple_shape(content.structured)
    if not content.text.strip():
        raise ValidationError("内容不能为空")
    seq = uow.events.next_seq(act_id)
    aud = audience(kind, sub, cast, driver.id, author.seat_id)
    e = Event(
        id=new_event_id(),
        channel_id=channel_id,
        sub_channel_id=sub_channel_id,
        act_id=act_id,
        seq=seq,
        kind=kind,  # type: ignore[arg-type]
        author=author,
        content=content,
        audience_seat_ids=aud,
        run_id=run_id,
        created_at=uow.clock.now(),
        sub_channel_kind=sub.kind if sub else None,
    )
    uow.events.add(e)
    uow.collect(
        EventAppended(
            channel_id=channel_id,
            act_id=act_id,
            event_id=e.id,
            sub_channel_id=sub_channel_id,
            audience_seat_ids=aud,
            run_id=run_id,
        )
    )
    logger.info(
        "event appended id=%s act=%s seq=%d kind=%s scope=%s audience=%d run=%s",
        e.id,
        act_id,
        seq,
        kind,
        scope,
        len(aud),
        run_id,
    )
    return e


def open_sub_channel(
    uow: ChannelUow,
    cast_provider: ActCastProvider,
    *,
    channel_id: str,
    act_id: str,
    kind: str,
    member_seat_ids: Sequence[str] = (),
    cue_level: str | None = None,
    place_hint: str | None = None,
    opened_by: str = "driver",
    run_id: str | None = None,
) -> SubChannel:
    cast = _draft_cast(cast_provider, act_id)
    c = uow.channels.get(channel_id)
    if c is None:
        raise NotFound("channel", channel_id)
    if not allows(c.permissions, kind):
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "这种写法不允许这类私下场次", {"kind": kind})
    driver = uow.seats.driver_seat(channel_id)
    seats = {s.id: s for s in uow.seats.by_channel(channel_id)}
    open_same = [s for s in uow.sub_channels.by_act(act_id, status="open") if s.kind == kind]
    members = tuple(dict.fromkeys(member_seat_ids))
    if kind == "private":
        if len(members) < 2:
            raise ValidationError("私下说话至少要两个人")
        if driver.id in members:
            raise ValidationError("驱动席不是戏里的人，不能加入私下场次")
        for sid in members:
            s = seats.get(sid)
            if s is None or s.role != "character" or sid not in cast.present_seat_ids:
                raise ValidationError("私下场次的成员必须是本幕在场的角色", {"seat_id": sid})
    elif kind == "director":
        targets = [m for m in members if m != driver.id]
        if len(targets) != 1:
            raise ValidationError("幕前指令只对一个席位")
        target = targets[0]
        if target not in seats or seats[target].role != "character" or target not in cast.present_seat_ids:
            raise ValidationError("幕前指令的对象必须是本幕在场的角色", {"seat_id": target})
        if any(target in s.member_seat_ids for s in open_same):
            raise ValidationError("这个席位已经有一段进行中的幕前指令")
        members = (driver.id, target)
    elif kind == "adjudication":
        if open_same:
            raise ValidationError("本幕已经有进行中的裁定")
        members = (driver.id,)
    elif kind == "ooc":
        if open_same:
            raise ValidationError("本幕已经有进行中的桌外")
        members = tuple(s.id for s in seats.values() if s.role == "character" and s.occupant.kind != "vacant")
        if not members:
            raise ValidationError("没有可以进入桌外的席位")
    else:
        raise ValidationError("未知的私下场次类型", {"kind": kind})
    sub = SubChannel(
        id=new_sub_channel_id(),
        channel_id=channel_id,
        act_id=act_id,
        kind=kind,  # type: ignore[arg-type]
        member_seat_ids=members,
        opened_by=opened_by,  # type: ignore[arg-type]
        cue_level=(cue_level or c.settings.cue_level_default),  # type: ignore[arg-type]
        place_hint=place_hint,
        run_id=run_id,
        created_at=uow.clock.now(),
    )
    uow.sub_channels.add(sub)
    uow.collect(SubChannelOpened(channel_id=channel_id, act_id=act_id, sub_channel_id=sub.id, member_seat_ids=members))
    logger.info("sub channel opened id=%s act=%s kind=%s members=%s", sub.id, act_id, kind, members)
    return sub


def ensure_sub_channel(
    uow: ChannelUow,
    cast_provider: ActCastProvider,
    *,
    channel_id: str,
    act_id: str,
    kind: str,
    member_seat_ids: Sequence[str],
    opened_by: str = "driver",
    run_id: str | None = None,
) -> SubChannel:
    """幂等：同幕同 kind 同成员集的 open 子 channel 直接复用。"""
    want = set(member_seat_ids)
    for s in uow.sub_channels.by_act(act_id, status="open"):
        if s.kind == kind and (set(s.member_seat_ids) == want or kind in ("adjudication", "ooc")):
            return s
    return open_sub_channel(
        uow,
        cast_provider,
        channel_id=channel_id,
        act_id=act_id,
        kind=kind,
        member_seat_ids=member_seat_ids,
        opened_by=opened_by,
        run_id=run_id,
    )


def request_sub_channel(
    uow: ChannelUow,
    cast_provider: ActCastProvider,
    probe: EntityProbe,
    *,
    channel_id: str,
    act_id: str,
    requester_seat_id: str,
    kind: str,
    with_seat_ids: Sequence[str],
    run_id: str | None = None,
) -> Event:
    """Agent / 人类席位只能申请（PRD §6.4）：产生 kind=request 的事件，受众仅驱动席。"""
    c = uow.channels.get(channel_id)
    if c is None:
        raise NotFound("channel", channel_id)
    if kind not in ("private", "ooc") or not allows(c.permissions, kind):
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "这种写法不允许这类私下场次", {"kind": kind})
    seats = {s.id: s for s in uow.seats.by_channel(channel_id)}

    def name(sid: str) -> str:
        s = seats.get(sid)
        return probe.display_name(s.entity_id) if s and s.entity_id else "某人"

    others = [w for w in with_seat_ids if w != requester_seat_id]
    text = f"{name(requester_seat_id)}想与{'、'.join(name(s) for s in others) or '旁人'}私下说几句"
    return append_event(
        uow,
        cast_provider,
        channel_id=channel_id,
        act_id=act_id,
        kind="request",
        author=Author.seat(requester_seat_id),
        content=Content(text=text),
        run_id=run_id,
    )


def close_sub_channel(
    uow: ChannelUow,
    cast_provider: ActCastProvider,
    probe: EntityProbe,
    sub_id: str,
    *,
    action_phrase: str | None = None,
    cue: str | None = None,
    classifier: ActionClassifier | None = None,
    phrases: Sequence[str] = ACTION_PHRASES,
    cues: Sequence[str] = CUE_WORDS,
) -> tuple[SubChannel, Event | None]:
    """只有私聊、且真的说了话才留痕；摘要的每个槽位都来自封闭集合（D-013、AC-CHN-06）。"""
    s = uow.sub_channels.get(sub_id)
    if s is None:
        raise NotFound("sub_channel", sub_id)
    if s.status != "open":
        raise ValidationError("这段私下场次已经结束")
    cast = _draft_cast(cast_provider, s.act_id)
    events = list(uow.events.by_sub_channel(s.id))
    summary: Event | None = None
    if s.kind == "private" and events:
        seats = {x.id: x for x in uow.seats.by_ids(s.member_seat_ids)}
        names = [
            probe.display_name(seats[m].entity_id)
            for m in s.member_seat_ids  # type: ignore[arg-type]
            if m in seats and seats[m].role == "character"
        ]
        place = s.place_hint or cast.scene_place or "一旁"
        transcript = [e.content.text for e in events]
        if action_phrase in phrases:
            p_idx = list(phrases).index(action_phrase)  # type: ignore[arg-type]
        else:
            p_idx = safe_index(_classify(classifier, transcript, phrases), len(phrases))
        c_idx: int | None = None
        if s.cue_level == "observable_cue":
            if cue in cues:
                c_idx = list(cues).index(cue)  # type: ignore[arg-type]
            else:
                raw = _classify(classifier, transcript, cues)
                ch = uow.channels.get(s.channel_id)
                if raw is None and ch is not None and ch.settings.cue_on_failure == "omit":
                    c_idx = None
                else:
                    c_idx = safe_index(raw, len(cues))
        text = render_degraded_summary(names, place, p_idx, c_idx, phrases, cues)
        summary = append_event(
            uow,
            cast_provider,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="degraded_summary",
            author=Author.system(),
            content=Content(text=text),
        )
    s = replace(s, status="closed", summary_event_id=summary.id if summary else None, closed_at=uow.clock.now())
    uow.sub_channels.save(s)
    uow.collect(
        SubChannelClosed(
            channel_id=s.channel_id,
            act_id=s.act_id,
            sub_channel_id=s.id,
            member_seat_ids=s.member_seat_ids,
            summary_event_id=summary.id if summary else None,
            summary_audience_seat_ids=summary.audience_seat_ids if summary else (),
        )
    )
    logger.info(
        "sub channel closed id=%s kind=%s events=%d summary=%s",
        s.id,
        s.kind,
        len(events),
        summary.id if summary else None,
    )
    return s, summary


def _classify(classifier: ActionClassifier | None, transcript: list[str], choices: Sequence[str]) -> int | None:
    if classifier is None:
        return None
    try:
        return classifier.classify(transcript, list(choices))
    except Exception:  # noqa: BLE001 - 分类失败绝不阻塞
        logger.warning("action classifier failed; falling back to first choice", exc_info=True)
        return None


def close_all_open_sub_channels(
    uow: ChannelUow,
    cast_provider: ActCastProvider,
    probe: EntityProbe,
    act_id: str,
    classifier: ActionClassifier | None = None,
    phrases: Sequence[str] = ACTION_PHRASES,
    cues: Sequence[str] = CUE_WORDS,
) -> list[Event]:
    out: list[Event] = []
    for s in uow.sub_channels.by_act(act_id, status="open"):
        _, ev = close_sub_channel(uow, cast_provider, probe, s.id, classifier=classifier, phrases=phrases, cues=cues)
        if ev is not None:
            out.append(ev)
    return out


def _reopen_after_summary_deleted(uow: ChannelUow, act_id: str, deleted: Sequence[str]) -> None:
    gone = set(deleted)
    for s in uow.sub_channels.by_act(act_id, status="closed"):
        if s.summary_event_id and s.summary_event_id in gone:
            uow.sub_channels.save(replace(s, status="open", summary_event_id=None, closed_at=None))
            logger.info("sub channel %s reopened because its summary was rolled back", s.id)


def truncate_draft_events(uow: ChannelUow, cast_provider: ActCastProvider, act_id: str, from_seq: int) -> list[str]:
    _draft_cast(cast_provider, act_id)
    deleted = list(uow.events.delete_from_seq(act_id, from_seq))
    _reopen_after_summary_deleted(uow, act_id, deleted)
    logger.info("draft events truncated act=%s from_seq=%d deleted=%d", act_id, from_seq, len(deleted))
    return deleted


def delete_run_events(uow: ChannelUow, cast_provider: ActCastProvider, act_id: str, run_id: str) -> list[str]:
    """run 回滚：只删 run_id == 本 run 的事件与本 run 开且已空的子 channel。"""
    _draft_cast(cast_provider, act_id)
    deleted = list(uow.events.delete_by_run(act_id, run_id))
    _reopen_after_summary_deleted(uow, act_id, deleted)
    removed_subs = uow.sub_channels.delete_empty_for_run(act_id, run_id)
    logger.info("run rollback act=%s run=%s events=%d sub_channels=%d", act_id, run_id, len(deleted), removed_subs)
    return deleted


def purge_draft(uow: ChannelUow, cast_provider: ActCastProvider, act_id: str) -> None:
    _draft_cast(cast_provider, act_id)
    uow.events.delete_by_act(act_id)
    uow.sub_channels.delete_by_act(act_id)
    logger.info("draft purged act=%s", act_id)
