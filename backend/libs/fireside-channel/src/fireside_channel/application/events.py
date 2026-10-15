"""写事件、开 / 关子 channel、回滚与清空（05-channel.md §4.3–4.6）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace

from fireside_ioc import BaseService
from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import EventAppended, EventCollector, SubChannelClosed, SubChannelOpened
from fireside_kernel.ids import ActId, ChannelId, EventId, RunId, SeatId, SubChannelId, new_event_id, new_sub_channel_id
from fireside_kernel.triple import validate_triple_shape

from fireside_channel.domain.model import ActCast, Author, Content, Event, Seat, SubChannel
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_channel.domain.permissions.presets import allows
from fireside_channel.domain.ports import (
    ActCastProvider,
    ActionClassifier,
    ChannelRepository,
    EntityProbe,
    EventRepository,
    SeatRepository,
    SubChannelRepository,
)
from fireside_channel.domain.rules import (
    ACTION_PHRASES,
    ALLOWED,
    CUE_WORDS,
    audience,
    render_degraded_summary,
    safe_index,
)

logger = logging.getLogger(__name__)


async def _draft_cast(cast_provider: ActCastProvider, act_id: ActId) -> ActCast:
    cast = await cast_provider.cast(act_id)
    if not cast.is_draft:
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿，不能再写")
    return cast


def _check_writable(m: PermissionMatrix, kind: str, scope: str, author: Author) -> None:
    """kind × scope × author 白名单 + 权限矩阵开关。"""
    if (kind, scope, author.kind) not in ALLOWED:
        raise ValidationError("这类内容不能写在这里", {"kind": kind, "scope": scope, "author": author.kind})
    if kind == "narration" and scope == "main" and author.kind == "driver" and not m.narrator:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "旁白没有开")
    if kind == "direction_note" and not m.director_channel:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "当前模式没有启用幕前指令")
    if kind.startswith("adjudication") and not m.adjudication:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "当前模式没有启用裁定")
    if kind == "ooc" and not m.ooc_channel:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "当前模式没有启用桌外说话")


def _check_seat_author(author: Author, scope: str, sub: SubChannel | None, cast: ActCast) -> None:
    if author.kind != "seat":
        return
    if scope == "main" and author.seat_id not in cast.present_seat_ids:
        raise ValidationError(
            "这个席位不在本幕场上", {"seat_id": author.seat_id, "present": sorted(cast.present_seat_ids)}
        )
    if sub is not None and author.seat_id not in sub.member_seat_ids:
        raise ValidationError("这个席位不在这段私下场次里", {"seat_id": author.seat_id})


def _is_present_character(sid: SeatId, seats: Mapping[SeatId, Seat], cast: ActCast) -> bool:
    s = seats.get(sid)
    return s is not None and s.role == "character" and sid in cast.present_seat_ids


def _private_members(
    members: tuple[SeatId, ...], driver_id: SeatId, seats: Mapping[SeatId, Seat], cast: ActCast
) -> tuple[SeatId, ...]:
    if len(members) < 2:
        raise ValidationError("私下说话至少要两个人")
    if driver_id in members:
        raise ValidationError("驱动席不是戏里的人，不能加入私下场次")
    for sid in members:
        if not _is_present_character(sid, seats, cast):
            raise ValidationError("私下场次的成员必须是本幕在场的角色", {"seat_id": sid})
    return members


def _director_members(
    members: tuple[SeatId, ...],
    driver_id: SeatId,
    seats: Mapping[SeatId, Seat],
    cast: ActCast,
    open_same: Sequence[SubChannel],
) -> tuple[SeatId, ...]:
    targets = [m for m in members if m != driver_id]
    if len(targets) != 1:
        raise ValidationError("幕前指令只对一个席位")
    target = targets[0]
    if not _is_present_character(target, seats, cast):
        raise ValidationError("幕前指令的对象必须是本幕在场的角色", {"seat_id": target})
    if any(target in s.member_seat_ids for s in open_same):
        raise ValidationError("这个席位已经有一段进行中的幕前指令")
    return (driver_id, target)


def _ooc_members(seats: Mapping[SeatId, Seat], open_same: Sequence[SubChannel]) -> tuple[SeatId, ...]:
    if open_same:
        raise ValidationError("本幕已经有进行中的桌外")
    members = tuple(s.id for s in seats.values() if s.role == "character" and s.occupant.kind != "vacant")
    if not members:
        raise ValidationError("没有可以进入桌外的席位")
    return members


def _sub_channel_members(
    kind: str,
    members: tuple[SeatId, ...],
    *,
    driver_id: SeatId,
    seats: Mapping[SeatId, Seat],
    cast: ActCast,
    open_same: Sequence[SubChannel],
) -> tuple[SeatId, ...]:
    """按子 channel 类型校验并规整成员集。"""
    if kind == "private":
        return _private_members(members, driver_id, seats, cast)
    if kind == "director":
        return _director_members(members, driver_id, seats, cast, open_same)
    if kind == "adjudication":
        if open_same:
            raise ValidationError("本幕已经有进行中的裁定")
        return (driver_id,)
    if kind == "ooc":
        return _ooc_members(seats, open_same)
    raise ValidationError("未知的私下场次类型", {"kind": kind})


async def _classify(
    classifier: ActionClassifier | None, transcript: list[str], choices: Sequence[str], attribution: ModelAttribution
) -> int | None:
    if classifier is None:
        return None
    try:
        return await classifier.classify(transcript, list(choices), attribution=attribution)
    except Exception:  # noqa: BLE001 - 分类失败绝不阻塞
        logger.warning("action classifier failed; falling back to first choice", exc_info=True)
        return None


class ChannelEventService(BaseService):
    """事件、子 channel、回滚与清空的用例。"""

    channels: ChannelRepository
    clock: Clock
    events: EventRepository
    seats: SeatRepository
    sub_channels: SubChannelRepository
    collector: EventCollector

    async def _open_sub_for_write(self, act_id: ActId, sub_channel_id: SubChannelId | None) -> SubChannel | None:
        if not sub_channel_id:
            return None
        sub = await self.sub_channels.get(sub_channel_id)
        if sub is None or sub.act_id != act_id:
            raise NotFound("sub_channel", sub_channel_id)
        if sub.status != "open":
            raise ValidationError("这段私下场次已经结束")
        return sub

    async def audience_of(
        self,
        cast_provider: ActCastProvider,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        kind: str,
        author_seat_id: SeatId | None,
        sub_channel_id: SubChannelId | None = None,
    ) -> tuple[SeatId, ...]:
        """一条内容此刻写下时的受众快照（只读，不校验可写）：与 ``append_event`` 用同一条规则（INV-1）。

        回合进行中的实时文字按它推送，落库后的事件受众与它一致。
        """
        cast = await cast_provider.cast(act_id)
        sub = await self._open_sub_for_write(act_id, sub_channel_id)
        driver = await self.seats.driver_seat(channel_id)
        return audience(kind, sub, cast, driver.id, author_seat_id)

    async def append_event(
        self,
        cast_provider: ActCastProvider,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        kind: str,
        author: Author,
        content: Content,
        sub_channel_id: SubChannelId | None = None,
        run_id: RunId | None = None,
    ) -> Event:
        """幕内全序 seq、受众快照、kind × scope × author × 矩阵四重校验（§4.3）。"""
        cast = await _draft_cast(cast_provider, act_id)
        c = await self.channels.get(channel_id)
        if c is None:
            raise NotFound("channel", channel_id)
        sub = await self._open_sub_for_write(act_id, sub_channel_id)
        scope = sub.kind if sub else "main"
        _check_writable(c.permissions, kind, scope, author)
        driver = await self.seats.driver_seat(channel_id)
        _check_seat_author(author, scope, sub, cast)
        if content.structured is not None:
            validate_triple_shape(content.structured)
        if not content.text.strip():
            raise ValidationError("内容不能为空")
        seq = await self.events.next_seq(act_id)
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
            created_at=self.clock.now(),
            sub_channel_kind=sub.kind if sub else None,
        )
        await self.events.add(e)
        self.collector.collect(
            EventAppended(
                channel_id=channel_id,
                act_id=act_id,
                event_id=e.id,
                sub_channel_id=sub_channel_id,
                audience_seat_ids=aud,
                run_id=run_id,
                kind=kind,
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

    async def open_sub_channel(
        self,
        cast_provider: ActCastProvider,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        kind: str,
        member_seat_ids: Sequence[SeatId] = (),
        cue_level: str | None = None,
        place_hint: str | None = None,
        opened_by: str = "driver",
        run_id: RunId | None = None,
    ) -> SubChannel:
        cast = await _draft_cast(cast_provider, act_id)
        c = await self.channels.get(channel_id)
        if c is None:
            raise NotFound("channel", channel_id)
        if not allows(c.permissions, kind):
            raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "当前模式不允许这类私下场次", {"kind": kind})
        driver = await self.seats.driver_seat(channel_id)
        seats = {s.id: s for s in await self.seats.by_channel(channel_id)}
        open_same = [s for s in await self.sub_channels.by_act(act_id, status="open") if s.kind == kind]
        members = _sub_channel_members(
            kind,
            tuple(dict.fromkeys(member_seat_ids)),
            driver_id=driver.id,
            seats=seats,
            cast=cast,
            open_same=open_same,
        )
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
            created_at=self.clock.now(),
        )
        await self.sub_channels.add(sub)
        self.collector.collect(
            SubChannelOpened(channel_id=channel_id, act_id=act_id, sub_channel_id=sub.id, member_seat_ids=members)
        )
        logger.info("sub channel opened id=%s act=%s kind=%s members=%s", sub.id, act_id, kind, members)
        return sub

    async def ensure_sub_channel(
        self,
        cast_provider: ActCastProvider,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        kind: str,
        member_seat_ids: Sequence[SeatId],
        opened_by: str = "driver",
        run_id: RunId | None = None,
    ) -> SubChannel:
        """幂等：同幕同 kind 同成员集的 open 子 channel 直接复用。"""
        want = set(member_seat_ids)
        for s in await self.sub_channels.by_act(act_id, status="open"):
            if s.kind == kind and (set(s.member_seat_ids) == want or kind in ("adjudication", "ooc")):
                return s
        return await self.open_sub_channel(
            cast_provider,
            channel_id=channel_id,
            act_id=act_id,
            kind=kind,
            member_seat_ids=member_seat_ids,
            opened_by=opened_by,
            run_id=run_id,
        )

    async def request_sub_channel(
        self,
        cast_provider: ActCastProvider,
        probe: EntityProbe,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        requester_seat_id: SeatId,
        kind: str,
        with_seat_ids: Sequence[SeatId],
        run_id: RunId | None = None,
    ) -> Event:
        """Agent / 人类席位只能申请（PRD §6.4）：产生 kind=request 的事件，受众仅驱动席。"""
        c = await self.channels.get(channel_id)
        if c is None:
            raise NotFound("channel", channel_id)
        if kind not in ("private", "ooc") or not allows(c.permissions, kind):
            raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "当前模式不允许这类私下场次", {"kind": kind})
        seats = {s.id: s for s in await self.seats.by_channel(channel_id)}

        async def name(sid: SeatId) -> str:
            s = seats.get(sid)
            return await probe.display_name(s.entity_id) if s and s.entity_id else "某人"

        others = [w for w in with_seat_ids if w != requester_seat_id]
        other_names = [await name(s) for s in others]
        text = f"{await name(requester_seat_id)}想与{'、'.join(other_names) or '旁人'}私下说几句"
        return await self.append_event(
            cast_provider,
            channel_id=channel_id,
            act_id=act_id,
            kind="request",
            author=Author.seat(requester_seat_id),
            content=Content(text=text),
            run_id=run_id,
        )

    async def close_sub_channel(
        self,
        cast_provider: ActCastProvider,
        probe: EntityProbe,
        sub_id: SubChannelId,
        *,
        action_phrase: str | None = None,
        cue: str | None = None,
        classifier: ActionClassifier | None = None,
        phrases: Sequence[str] = ACTION_PHRASES,
        cues: Sequence[str] = CUE_WORDS,
    ) -> tuple[SubChannel, Event | None]:
        """只有私聊、且真的说了话才留痕；摘要的每个槽位都来自封闭集合（D-013、AC-CHN-06）。"""
        s = await self.sub_channels.get(sub_id)
        if s is None:
            raise NotFound("sub_channel", sub_id)
        if s.status != "open":
            raise ValidationError("这段私下场次已经结束")
        cast = await _draft_cast(cast_provider, s.act_id)
        events = list(await self.events.by_sub_channel(s.id))
        summary: Event | None = None
        if s.kind == "private" and events:
            channel = await self.channels.get(s.channel_id)
            attribution = ModelAttribution(
                world_id=channel.world_id if channel else None, channel_id=s.channel_id, act_id=s.act_id
            )
            seats = {x.id: x for x in await self.seats.by_ids(s.member_seat_ids)}
            names = [
                await probe.display_name(seats[m].entity_id)  # type: ignore[arg-type]
                for m in s.member_seat_ids
                if m in seats and seats[m].role == "character"
            ]
            place = s.place_hint or cast.scene_place or "一旁"
            transcript = [e.content.text for e in events]
            if action_phrase in phrases:
                p_idx = list(phrases).index(action_phrase)  # type: ignore[arg-type]
            else:
                p_idx = safe_index(await _classify(classifier, transcript, phrases, attribution), len(phrases))
            c_idx: int | None = None
            if s.cue_level == "observable_cue":
                if cue in cues:
                    c_idx = list(cues).index(cue)  # type: ignore[arg-type]
                else:
                    raw = await _classify(classifier, transcript, cues, attribution)
                    ch = await self.channels.get(s.channel_id)
                    if raw is None and ch is not None and ch.settings.cue_on_failure == "omit":
                        c_idx = None
                    else:
                        c_idx = safe_index(raw, len(cues))
            text = render_degraded_summary(names, place, p_idx, c_idx, phrases, cues)
            summary = await self.append_event(
                cast_provider,
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind="degraded_summary",
                author=Author.system(),
                content=Content(text=text),
            )
        s = replace(s, status="closed", summary_event_id=summary.id if summary else None, closed_at=self.clock.now())
        await self.sub_channels.save(s)
        self.collector.collect(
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

    async def close_all_open_sub_channels(
        self,
        cast_provider: ActCastProvider,
        probe: EntityProbe,
        act_id: ActId,
        classifier: ActionClassifier | None = None,
        phrases: Sequence[str] = ACTION_PHRASES,
        cues: Sequence[str] = CUE_WORDS,
    ) -> list[Event]:
        out: list[Event] = []
        for s in await self.sub_channels.by_act(act_id, status="open"):
            _, ev = await self.close_sub_channel(
                cast_provider, probe, s.id, classifier=classifier, phrases=phrases, cues=cues
            )
            if ev is not None:
                out.append(ev)
        return out

    async def _reopen_after_summary_deleted(self, act_id: ActId, deleted: Sequence[str]) -> None:
        gone = set(deleted)
        for s in await self.sub_channels.by_act(act_id, status="closed"):
            if s.summary_event_id and s.summary_event_id in gone:
                await self.sub_channels.save(replace(s, status="open", summary_event_id=None, closed_at=None))
                logger.info("sub channel %s reopened because its summary was rolled back", s.id)

    async def truncate_draft_events(
        self, cast_provider: ActCastProvider, act_id: ActId, from_seq: int
    ) -> list[EventId]:
        await _draft_cast(cast_provider, act_id)
        deleted = list(await self.events.delete_from_seq(act_id, from_seq))
        await self._reopen_after_summary_deleted(act_id, deleted)
        logger.info("draft events truncated act=%s from_seq=%d deleted=%d", act_id, from_seq, len(deleted))
        return deleted

    async def delete_run_events(self, cast_provider: ActCastProvider, act_id: ActId, run_id: RunId) -> list[EventId]:
        """run 回滚：只删 run_id == 本 run 的事件与本 run 开且已空的子 channel。"""
        await _draft_cast(cast_provider, act_id)
        deleted = list(await self.events.delete_by_run(act_id, run_id))
        await self._reopen_after_summary_deleted(act_id, deleted)
        removed_subs = await self.sub_channels.delete_empty_for_run(act_id, run_id)
        logger.info("run rollback act=%s run=%s events=%d sub_channels=%d", act_id, run_id, len(deleted), removed_subs)
        return deleted

    async def purge_draft(self, cast_provider: ActCastProvider, act_id: ActId) -> None:
        await _draft_cast(cast_provider, act_id)
        await self.events.delete_by_act(act_id)
        await self.sub_channels.delete_by_act(act_id)
        logger.info("draft purged act=%s", act_id)
