"""声线与稿纸配音（19-media.md §4.9）。

- ``VoiceProfileService``：世界的旁白声线与人物声线（每个目标至多一条）。试听走普通生成作业（purpose=voice），
  采用试听 = 把那次的模型 / 参数 / 台词 / 产物写回声线。
- ``VoiceLineService``：给稿纸记录配音。排队（作者手动或剧本开了自动配音）→ 后台按剧本逐条执行：
  短写事务建作业并标记 running → **事务外** ``GenerationService.run_generation`` 调模型 → 短写事务写回结果。
  角色视图只看得见自己在受众里的记录的配音（INV-1：与稿纸同一份受众快照）。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, cast  # Any：仅开放 JSON 载荷（模型参数）

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import EventCollector, VoiceLinesChanged
from fireside_kernel.ids import (
    ActId,
    ChannelId,
    EntityId,
    EventId,
    GenerationId,
    MediaAssetId,
    SeatId,
    VoiceProfileId,
    WorldId,
    new_voice_profile_id,
)
from fireside_world.domain.ports import EntityRepository, WorldRepository

from fireside_media.config import MediaConfig
from fireside_media.domain import gen_types
from fireside_media.domain.generation import JobError
from fireside_media.domain.ports import (
    EventView,
    MediaAssetRepository,
    MediaChannelReader,
    MediaEventReader,
    MediaQuoteEstimator,
    MediaSeatReader,
    TransactionScope,
    VoiceLineRepository,
    VoiceProfileRepository,
)
from fireside_media.domain.voice import (
    DEFAULT_SETTINGS,
    NARRATOR,
    VOICE_MODES,
    ScriptLine,
    VoiceLine,
    VoiceMode,
    VoiceProfile,
    VoiceSettings,
    is_voiceable,
    line_text,
    voiced_by_character,
    wants_voice,
)

if TYPE_CHECKING:
    from fireside_media.application.generate import GenerationService

logger = logging.getLogger(__name__)

#: 这些失败说明后面的也会一样失败（没钥匙、服务不通、被拒绝鉴权）：同剧本排队中的一并标记失败，不再逐条撞墙
_STOP_CODES = frozenset({ErrorCode.E_PROVIDER_UNAVAILABLE.value, ErrorCode.E_MEDIA_POLICY.value})
_STOP_REASONS = frozenset({"auth", "missing_key"})


def _check_options(options: object) -> dict[str, Any]:
    # 声线参数是透传给生成网关的开放 JSON 对象（键随模型而变），与 ``StylePreset.options`` 同型
    if options is None:
        return {}
    if not isinstance(options, Mapping):
        raise ValidationError("声线参数应为对象", {"options": options})
    return {str(k): v for k, v in options.items() if v is not None and v != ""}


# ====================================================================== 声线
class VoiceProfileService(BaseService):
    """世界的旁白声线与人物声线。"""

    clock: Clock
    voice_profiles: VoiceProfileRepository
    media_assets: MediaAssetRepository
    worlds: WorldRepository
    entities: EntityRepository

    async def list_voice_profiles(self, world_id: WorldId) -> list[VoiceProfile]:
        return list(await self.voice_profiles.list(world_id))

    async def get_voice_profile(self, profile_id: VoiceProfileId) -> VoiceProfile:
        p = await self.voice_profiles.get(profile_id)
        if p is None:
            raise NotFound("voice_profile", profile_id, "声线不存在")
        return p

    async def _check_target(self, world_id: WorldId, entity_id: EntityId | None) -> None:
        if await self.worlds.get(world_id) is None:
            raise NotFound("world", world_id, "世界不存在")
        if entity_id is None:
            return
        e = await self.entities.get(entity_id)
        if e is None or e.world_id != world_id:
            raise ValidationError("人物不在这个世界", {"entity_id": entity_id})
        if e.kind != "character":
            raise ValidationError("只有人物可以设置声线", {"entity_id": entity_id, "kind": e.kind})

    async def _check_sample(self, world_id: WorldId, asset_id: MediaAssetId | None) -> MediaAssetId | None:
        if asset_id is None:
            return None
        a = await self.media_assets.get(asset_id)
        if a is None or a.world_id != world_id:
            raise ValidationError("试听音频必须是本世界的素材", {"sample_asset_id": asset_id})
        if a.kind != "audio":
            raise ValidationError("试听音频必须是音频", {"sample_asset_id": asset_id, "kind": a.kind})
        return a.id

    async def save_voice_profile(
        self,
        world_id: WorldId,
        *,
        entity_id: EntityId | None,
        model: str | None = None,
        options: Mapping[str, object] | None = None,
        sample_text: str = "",
        sample_asset_id: MediaAssetId | None = None,
    ) -> VoiceProfile:
        """写入（或覆盖）一个目标的声线；``entity_id = None`` 为旁白。模型与参数在试听 / 配音时由网关校验。"""
        await self._check_target(world_id, entity_id)
        sample = await self._check_sample(world_id, sample_asset_id)
        now = self.clock.now()
        cur = await self.voice_profiles.for_target(world_id, entity_id)
        p = VoiceProfile(
            id=cur.id if cur else new_voice_profile_id(),
            world_id=world_id,
            entity_id=entity_id,
            model=(model or "").strip() or None,
            options=_check_options(options),
            sample_text=sample_text.strip(),
            sample_asset_id=sample,
            created_at=cur.created_at if cur else now,
            updated_at=now,
        )
        await self.voice_profiles.save(p)
        logger.info(
            "voice profile saved id=%s world=%s target=%s model=%s options=%s",
            p.id,
            world_id,
            p.target_key,
            p.model,
            sorted(p.options),
        )
        return p

    async def delete_voice_profile(self, profile_id: VoiceProfileId) -> None:
        p = await self.get_voice_profile(profile_id)
        await self.voice_profiles.delete(profile_id)
        logger.info("voice profile deleted id=%s world=%s target=%s", profile_id, p.world_id, p.target_key)


# ====================================================================== 配音
VoiceLineState = Literal["none", "idle", "queued", "running", "failed"]


@dataclass(frozen=True, kw_only=True)
class VoiceLineView:
    """一条可配音记录的配音状态（``none`` = 还没配过）。"""

    event_id: EventId
    act_id: ActId
    speaker_entity_id: EntityId | None
    status: VoiceLineState
    has_audio: bool
    asset_id: MediaAssetId | None  # 当前配音的素材 id（前端拿它做缓存键：重配后换新）
    duration_ms: int | None
    stale: bool  # 有配音，但声线改过了
    characters: int
    error: JobError | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "act_id": self.act_id,
            "speaker_entity_id": self.speaker_entity_id,
            "status": self.status,
            "has_audio": self.has_audio,
            "asset_id": self.asset_id,
            "duration_ms": self.duration_ms,
            "stale": self.stale,
            "characters": self.characters,
            "error": self.error.to_dict() if self.error else None,
        }


@dataclass(frozen=True, kw_only=True)
class VoiceQuote:
    lines: int
    characters: int
    total_usd_micros: int
    cost_unknown: bool
    skipped: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "lines": self.lines,
            "characters": self.characters,
            "total_usd_micros": self.total_usd_micros,
            "cost_unknown": self.cost_unknown,
            "skipped": self.skipped,
        }


@dataclass(frozen=True, kw_only=True)
class VoiceEnqueueResult:
    queued: tuple[EventId, ...]
    quote: VoiceQuote

    def to_dict(self) -> dict[str, Any]:
        return {"queued": list(self.queued), "quote": self.quote.to_dict()}


@dataclass(frozen=True, kw_only=True)
class _Voices:
    """一次计算用的人物与声线：说话人名字、席位上的人物、各目标的声线。"""

    world_id: WorldId
    names: Mapping[EntityId, str]
    seat_entities: Mapping[SeatId, EntityId | None]
    profiles: Mapping[str, VoiceProfile]

    def settings(self, speaker: EntityId | None) -> VoiceSettings:
        p = self.profiles.get(speaker or NARRATOR)
        return p.settings if p else DEFAULT_SETTINGS


@dataclass(frozen=True, kw_only=True)
class _Selected:
    line: ScriptLine
    current: VoiceLine | None
    settings: VoiceSettings


@dataclass(frozen=True, kw_only=True)
class _Begun:
    """取出的一条排队配音；``job_id = None`` 表示这条已判定无法配音（记录没了 / 无可念内容），直接跳过。"""

    line: VoiceLine
    job_id: GenerationId | None


class VoiceLineService(BaseService):
    """稿纸配音：查询状态、报价、排队、取消、后台逐条执行、启动恢复。"""

    clock: Clock
    collector: EventCollector
    transaction: TransactionScope
    voice_lines: VoiceLineRepository
    voice_profiles: VoiceProfileRepository
    media_assets: MediaAssetRepository
    events: MediaEventReader
    seats: MediaSeatReader
    channels: MediaChannelReader
    entities: EntityRepository
    quoter: MediaQuoteEstimator
    config: MediaConfig
    generation_service: GenerationService

    def _changed(self, channel_id: ChannelId, event_ids: Iterable[EventId]) -> None:
        """配音状态变了 → 提交后推给打开这个剧本的客户端（30-contracts/02-realtime.md ``voice.changed``）。"""
        ids = tuple(dict.fromkeys(event_ids))
        if ids:
            self.collector.collect(VoiceLinesChanged(channel_id=channel_id, event_ids=ids))

    # ------------------------------------------------------------------ 稿纸 → 配音行
    async def _world_of(self, channel_id: ChannelId) -> WorldId:
        ch = await self.channels.get(channel_id)
        if ch is None:
            raise NotFound("channel", channel_id, "剧本不存在")
        return ch.world_id

    async def _voices(self, world_id: WorldId, events: Sequence[EventView]) -> _Voices:
        seat_ids = {e.author.seat_id for e in events if e.author.seat_id}
        seats = await self.seats.by_ids(seat_ids) if seat_ids else ()
        entities = await self.entities.list(world_id, kind="character", include_archived=True)
        profiles = await self.voice_profiles.list(world_id)
        return _Voices(
            world_id=world_id,
            names={e.id: e.name for e in entities},
            seat_entities={s.id: s.entity_id for s in seats},
            profiles={p.target_key: p for p in profiles},
        )

    @staticmethod
    def _script_line(e: EventView, voices: _Voices) -> ScriptLine | None:
        if not is_voiceable(e.kind, e.sub_channel_kind):
            return None
        actor = voices.seat_entities.get(e.author.seat_id) if e.author.seat_id else None
        text = line_text(e.kind, e.content.text, actor_name=voices.names.get(actor) if actor else None)
        if text is None:
            return None
        speaker = actor if voiced_by_character(e.kind) else None
        return ScriptLine(
            event_id=e.id,
            channel_id=e.channel_id,
            act_id=e.act_id,
            seq=e.seq,
            kind=e.kind,
            speaker_entity_id=speaker,
            speaker_name=voices.names.get(speaker, "") if speaker else "旁白",
            text=text,
            audience_seat_ids=tuple(e.audience_seat_ids),
        )

    async def _events(
        self, channel_id: ChannelId, *, act_ids: Sequence[ActId] = (), event_ids: Iterable[EventId] = ()
    ) -> list[EventView]:
        ids = list(dict.fromkeys(event_ids))
        found: list[EventView] = []
        if ids:
            found.extend(await self.events.get_many(ids))
        if act_ids:
            found.extend(await self.events.by_acts(list(dict.fromkeys(act_ids))))
        seen: set[EventId] = set()
        out: list[EventView] = []
        for e in found:
            if e.id in seen:
                continue
            seen.add(e.id)
            if e.channel_id != channel_id:
                raise ValidationError("记录不属于这个剧本", {"event_id": e.id, "channel_id": channel_id})
            out.append(e)
        missing = set(ids) - seen
        if missing:
            raise NotFound("event", sorted(missing)[0], "记录不存在")
        return out

    async def _script(
        self, channel_id: ChannelId, *, act_ids: Sequence[ActId] = (), event_ids: Iterable[EventId] = ()
    ) -> tuple[_Voices, list[ScriptLine]]:
        world_id = await self._world_of(channel_id)
        events = await self._events(channel_id, act_ids=act_ids, event_ids=event_ids)
        voices = await self._voices(world_id, events)
        lines = [sl for e in events if (sl := self._script_line(e, voices)) is not None]
        return voices, lines

    # ------------------------------------------------------------------ 查询
    async def list_lines(
        self, channel_id: ChannelId, act_ids: Sequence[ActId], *, as_seat: SeatId | None = None
    ) -> list[VoiceLineView]:
        """这些幕里每条可配音记录的配音状态。角色视图只含受众里有自己的记录。"""
        voices, lines = await self._script(channel_id, act_ids=act_ids)
        if as_seat is not None:
            lines = [sl for sl in lines if as_seat in sl.audience_seat_ids]
        current = await self.voice_lines.by_events(sl.event_id for sl in lines)
        out: list[VoiceLineView] = []
        for sl in lines:
            cur = current.get(sl.event_id)
            expected = voices.settings(sl.speaker_entity_id).signature(sl.text)
            out.append(
                VoiceLineView(
                    event_id=sl.event_id,
                    act_id=sl.act_id,
                    speaker_entity_id=sl.speaker_entity_id,
                    status=cur.status if cur else "none",
                    has_audio=bool(cur and cur.asset_id),
                    asset_id=cur.asset_id if cur else None,
                    duration_ms=cur.duration_ms if cur else None,
                    stale=bool(cur and cur.asset_id and cur.signature != expected),
                    characters=len(sl.text),
                    error=cur.error if cur and cur.status == "failed" else None,
                )
            )
        return out

    async def audio_for(self, channel_id: ChannelId, event_id: EventId, *, as_seat: SeatId | None) -> MediaAssetId:
        """一条记录当前配音的素材 id；角色视图须在那条记录的受众里（INV-1），否则一律当作不存在。"""
        found = await self.events.get_many([event_id])
        event = found[0] if found else None
        if event is None or event.channel_id != channel_id:
            raise NotFound("voice_line", event_id, "这条记录没有配音")
        if as_seat is not None and as_seat not in event.audience_seat_ids:
            logger.info("voice audio hidden from seat=%s event=%s", as_seat, event_id)
            raise NotFound("voice_line", event_id, "这条记录没有配音")
        line = await self.voice_lines.get(event_id)
        if line is None or line.asset_id is None:
            raise NotFound("voice_line", event_id, "这条记录没有配音")
        return line.asset_id

    # ------------------------------------------------------------------ 报价与排队
    async def _select(
        self,
        channel_id: ChannelId,
        *,
        event_ids: Sequence[EventId],
        act_ids: Sequence[ActId],
        mode: str,
    ) -> tuple[_Voices, list[_Selected], int]:
        if mode not in VOICE_MODES:
            raise ValidationError("配音范围不正确", {"mode": mode, "allowed": sorted(VOICE_MODES)})
        checked = cast(VoiceMode, mode)  # 已按 VOICE_MODES 校验
        if not event_ids and not act_ids:
            raise ValidationError("请选择要配音的记录或幕")
        voices, lines = await self._script(channel_id, act_ids=act_ids, event_ids=event_ids)
        current = await self.voice_lines.by_events(sl.event_id for sl in lines)
        chosen: list[_Selected] = []
        for sl in lines:
            settings = voices.settings(sl.speaker_entity_id)
            cur = current.get(sl.event_id)
            if wants_voice(cur, settings.signature(sl.text), checked):
                chosen.append(_Selected(line=sl, current=cur, settings=settings))
        return voices, chosen, len(lines) - len(chosen)

    async def _quote(self, voices: _Voices, chosen: Sequence[_Selected], skipped: int) -> VoiceQuote:
        total, unknown, chars = 0, False, 0
        for sel in chosen:
            q = await self.quoter.quote(
                gen_types.purpose_value("voice"),
                dict(sel.settings.options),
                1,
                gen_types.make_ctx(
                    world_id=voices.world_id,
                    job_id=None,
                    act_id=sel.line.act_id,
                    entity_id=sel.line.speaker_entity_id,
                    channel_id=sel.line.channel_id,
                    model_override=sel.settings.model,
                ),
                characters=len(sel.line.text),
            )
            plain = gen_types.as_plain_dict(q) or {}
            amount = plain.get("total_usd_micros")
            total += amount if isinstance(amount, int) else 0
            unknown = unknown or bool(plain.get("cost_unknown"))
            chars += len(sel.line.text)
        return VoiceQuote(
            lines=len(chosen), characters=chars, total_usd_micros=total, cost_unknown=unknown, skipped=skipped
        )

    async def quote_lines(
        self,
        channel_id: ChannelId,
        *,
        event_ids: Sequence[EventId] = (),
        act_ids: Sequence[ActId] = (),
        mode: str = "missing",
    ) -> VoiceQuote:
        """零模型调用的报价：按每条记录的说话人声线与字数估算。"""
        voices, chosen, skipped = await self._select(channel_id, event_ids=event_ids, act_ids=act_ids, mode=mode)
        return await self._quote(voices, chosen, skipped)

    async def enqueue(
        self,
        channel_id: ChannelId,
        *,
        event_ids: Sequence[EventId] = (),
        act_ids: Sequence[ActId] = (),
        mode: str = "missing",
        generation_enabled: bool | None = None,
    ) -> VoiceEnqueueResult:
        """把选中的记录排进配音队列（调用方随后启动该剧本的配音任务）。已在排队 / 生成中的不重复排。"""
        enabled = self.config.generation_enabled if generation_enabled is None else generation_enabled
        if not enabled:
            raise PreconditionFailed(ErrorCode.E_MEDIA_POLICY, "生成功能已在设置中关闭", {"channel_id": channel_id})
        voices, chosen, skipped = await self._select(channel_id, event_ids=event_ids, act_ids=act_ids, mode=mode)
        quote = await self._quote(voices, chosen, skipped)
        now = self.clock.now()
        for sel in chosen:
            sl = sel.line
            base = sel.current or VoiceLine(
                event_id=sl.event_id,
                world_id=voices.world_id,
                channel_id=sl.channel_id,
                act_id=sl.act_id,
                created_at=now,
                updated_at=now,
            )
            await self.voice_lines.save(base.queue(now, speaker_entity_id=sl.speaker_entity_id))
        queued = tuple(sel.line.event_id for sel in chosen)
        self._changed(channel_id, queued)
        logger.info(
            "voice lines queued channel=%s mode=%s queued=%d skipped=%d chars=%d",
            channel_id,
            mode,
            len(queued),
            skipped,
            quote.characters,
        )
        return VoiceEnqueueResult(queued=queued, quote=quote)

    async def cancel_queued(self, channel_id: ChannelId) -> int:
        """撤下这个剧本还在排队的配音（正在生成的那条会照常完成）。"""
        lines = await self.voice_lines.by_status(["queued"], channel_id=channel_id)
        now = self.clock.now()
        for line in lines:
            await self.voice_lines.save(line.cancel(now))
        self._changed(channel_id, (line.event_id for line in lines))
        logger.info("voice lines cancelled channel=%s count=%d", channel_id, len(lines))
        return len(lines)

    async def recover_interrupted(self) -> list[EventId]:
        """进程启动时：排队中 / 生成中的配音 → 失败（E_INTERRUPTED）；作者可再点"补齐配音"。"""
        now = self.clock.now()
        out: list[EventId] = []
        by_channel: dict[ChannelId, list[EventId]] = {}
        for line in await self.voice_lines.by_status(["queued", "running"]):
            await self.voice_lines.save(
                line.fail(now, code=ErrorCode.E_INTERRUPTED.value, message="进程重启，配音已中断")
            )
            out.append(line.event_id)
            by_channel.setdefault(line.channel_id, []).append(line.event_id)
        for channel_id, event_ids in by_channel.items():
            self._changed(channel_id, event_ids)
        if out:
            logger.warning("recovered %d interrupted voice line(s)", len(out))
        return out

    # ------------------------------------------------------------------ 后台执行
    async def _begin_next(self, channel_id: ChannelId) -> _Begun | None:
        """短写事务：取最早排队的一条 → 建生成作业 → 标记 running。没有排队的返回 ``None``。"""
        async with self.transaction():
            line = await self.voice_lines.next_queued(channel_id)
            if line is None:
                return None
            now = self.clock.now()
            try:
                voices, lines = await self._script(channel_id, event_ids=[line.event_id])
            except NotFound:
                logger.info("voice line event=%s no longer exists; dropped from queue", line.event_id)
                await self.voice_lines.save(line.fail(now, code=ErrorCode.E_NOT_FOUND.value, message="记录已不存在"))
                self._changed(channel_id, [line.event_id])
                return _Begun(line=line, job_id=None)
            if not lines:
                await self.voice_lines.save(
                    line.fail(now, code=ErrorCode.E_VALIDATION.value, message="这条记录没有可念的内容")
                )
                self._changed(channel_id, [line.event_id])
                return _Begun(line=line, job_id=None)
            sl = lines[0]
            settings = voices.settings(sl.speaker_entity_id)
            job = await self.generation_service.create_voice_line_job(
                world_id=voices.world_id,
                channel_id=channel_id,
                act_id=sl.act_id,
                speaker_entity_id=sl.speaker_entity_id,
                text=sl.text,
                model=settings.model,
                options=settings.options,
                title_hint=f"{sl.speaker_name}：{sl.text}",
            )
            started = replace(line, speaker_entity_id=sl.speaker_entity_id).start(
                now, generation_id=job.id, signature=settings.signature(sl.text)
            )
            await self.voice_lines.save(started)
            self._changed(channel_id, [started.event_id])
        return _Begun(line=started, job_id=job.id)

    async def _stop_queue(self, channel_id: ChannelId, err: JobError) -> None:
        """后面的也会同样失败：把这个剧本还在排队的一并标记失败。"""
        now = self.clock.now()
        rest = await self.voice_lines.by_status(["queued"], channel_id=channel_id)
        for other in rest:
            await self.voice_lines.save(other.fail(now, code=err.code, message=err.message, reason=err.reason))
        self._changed(channel_id, (other.event_id for other in rest))
        logger.warning(
            "voice queue stopped channel=%s: %d queued line(s) failed with %s", channel_id, len(rest), err.code
        )

    async def run_next(self, channel_id: ChannelId) -> bool:
        """配一条：返回 False = 这个剧本没有排队的配音了。不得在写事务内调用（会调模型）。"""
        if write_transaction.get():
            raise RuntimeError("run_next must not be called inside a write transaction (it calls the model)")
        begun = await self._begin_next(channel_id)
        if begun is None:
            return False
        if begun.job_id is None:
            return True
        job = await self.generation_service.run_generation(job_id=begun.job_id)
        event_id = begun.line.event_id
        async with self.transaction():
            cur = await self.voice_lines.get(event_id)
            if cur is None:
                logger.info("voice line event=%s vanished while rendering (rolled back)", event_id)
                return True
            now = self.clock.now()
            if job is not None and job.status == "succeeded" and job.output_asset_ids:
                asset_id = job.output_asset_ids[0]
                asset = await self.media_assets.get(asset_id)
                await self.voice_lines.save(
                    cur.done(now, asset_id=asset_id, duration_ms=asset.duration_ms if asset else None)
                )
                self._changed(channel_id, [event_id])
                logger.info("voice line done event=%s asset=%s", event_id, asset_id)
                return True
            err = (job.error if job is not None else None) or JobError(
                code=ErrorCode.E_INTERNAL.value, message="配音失败"
            )
            await self.voice_lines.save(cur.fail(now, code=err.code, message=err.message, reason=err.reason))
            self._changed(channel_id, [event_id])
            logger.warning("voice line failed event=%s code=%s reason=%s", event_id, err.code, err.reason)
            if err.code in _STOP_CODES or err.reason in _STOP_REASONS:
                await self._stop_queue(channel_id, err)
        return True


__all__ = [
    "VoiceEnqueueResult",
    "VoiceLineService",
    "VoiceLineState",
    "VoiceLineView",
    "VoiceProfileService",
    "VoiceQuote",
]
