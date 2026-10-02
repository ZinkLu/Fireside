"""剧本：建、改、矩阵、设置、归档；席位（05-channel.md §4.1–4.2）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace

from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import ChannelCreated, SeatChanged
from fireside_kernel.ids import new_channel_id, new_seat_id

from fireside_channel.domain.model import Channel, ChannelSettings, Occupant, Seat
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_channel.domain.permissions.presets import DEFAULT_PRESET, allows, from_preset, normalize
from fireside_channel.domain.ports import ChannelUow, EntityProbe

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class SeatSpec:
    entity_id: str
    occupant: Occupant | None = None


def get_channel(uow: ChannelUow, channel_id: str) -> Channel:
    c = uow.channels.get(channel_id)
    if c is None:
        raise NotFound("channel", channel_id)
    return c


def get_seat(uow: ChannelUow, seat_id: str) -> Seat:
    s = uow.seats.get(seat_id)
    if s is None:
        raise NotFound("seat", seat_id)
    return s


def create_channel(
    uow: ChannelUow,
    probe: EntityProbe,
    *,
    world_id: str,
    title: str,
    preset: str | None = None,
    matrix: PermissionMatrix | None = None,
    seats: Sequence[SeatSpec] = (),
    settings: ChannelSettings | None = None,
    owner_principal_id: str | None = None,
) -> Channel:
    if not title.strip():
        raise ValidationError("剧本需要一个标题")
    m = from_preset(preset) if preset and matrix is None else normalize(matrix or from_preset(DEFAULT_PRESET))
    now = uow.clock.now()
    c = Channel(
        id=new_channel_id(),
        world_id=world_id,
        title=title.strip(),
        permissions=m,
        settings=settings or ChannelSettings(),
        created_at=now,
        updated_at=now,
    )
    uow.channels.add(c)
    uow.seats.add(
        Seat(
            id=new_seat_id(),
            channel_id=c.id,
            role="driver",
            entity_id=None,
            occupant=Occupant(kind="human", principal_id=owner_principal_id),
            sort_order=0,
            created_at=now,
        )
    )
    seen: set[str] = set()
    for i, spec in enumerate(seats, start=1):
        if spec.entity_id in seen:
            raise ValidationError("同一个角色只能有一个席位", {"entity_id": spec.entity_id})
        seen.add(spec.entity_id)
        _add_seat(uow, probe, c, spec, sort_order=i)
    uow.collect(ChannelCreated(channel_id=c.id, world_id=world_id))
    logger.info("channel created id=%s world=%s preset=%s seats=%d", c.id, world_id, m.preset, len(seats))
    return c


def _add_seat(uow: ChannelUow, probe: EntityProbe, c: Channel, spec: SeatSpec, *, sort_order: int) -> Seat:
    if not probe.is_active_character(c.world_id, spec.entity_id):
        raise ValidationError("席位必须指向本世界一个在用的人物", {"entity_id": spec.entity_id})
    occ = spec.occupant or Occupant(kind="agent")
    if occ.kind == "agent" and occ.persona_kind is None:
        occ = replace(occ, persona_kind=c.permissions.agent_persona_kind)
    s = Seat(
        id=new_seat_id(),
        channel_id=c.id,
        role="character",
        entity_id=spec.entity_id,
        occupant=occ,
        sort_order=sort_order,
        created_at=uow.clock.now(),
    )
    uow.seats.add(s)
    logger.info("seat added id=%s channel=%s entity=%s occupant=%s", s.id, c.id, spec.entity_id, occ.kind)
    return s


def update_channel(uow: ChannelUow, channel_id: str, *, title: str | None = None, status: str | None = None) -> Channel:
    c = get_channel(uow, channel_id)
    if title is not None and not title.strip():
        raise ValidationError("剧本需要一个标题")
    if status is not None and status not in ("active", "completed", "archived"):
        raise ValidationError("未知的剧本状态", {"status": status})
    c = replace(
        c,
        title=title.strip() if title is not None else c.title,
        status=status or c.status,  # type: ignore[arg-type]
        updated_at=uow.clock.now(),
    )
    uow.channels.save(c)
    logger.info("channel updated id=%s status=%s", channel_id, c.status)
    return c


def archive_channel(uow: ChannelUow, channel_id: str) -> Channel:
    return update_channel(uow, channel_id, status="archived")


def update_permissions(
    uow: ChannelUow, channel_id: str, matrix: PermissionMatrix, *, draft_act_ids: Sequence[str] = ()
) -> Channel:
    """草稿幕上有 open 的、新矩阵不允许的子 channel ⇒ E_PERMISSION_MATRIX（草稿清单由调用方传入）。"""
    c = get_channel(uow, channel_id)
    m = normalize(matrix)
    offending = [
        s.id for act in draft_act_ids for s in uow.sub_channels.by_act(act, status="open") if not allows(m, s.kind)
    ]
    if offending:
        raise PreconditionFailed(
            ErrorCode.E_PERMISSION_MATRIX, "先关闭这些私下进行中的场次", {"open_sub_channels": offending}
        )
    c = replace(c, permissions=m, updated_at=uow.clock.now())
    uow.channels.save(c)
    logger.info("permissions updated channel=%s preset=%s", channel_id, m.preset)
    return c


def update_settings(uow: ChannelUow, channel_id: str, settings: ChannelSettings) -> Channel:
    c = get_channel(uow, channel_id)
    if settings.rounds_default < 1 or settings.rounds_default > 20:
        raise ValidationError("每次推演的轮数应在 1–20 之间")
    if settings.parallel_limit is not None and settings.parallel_limit < 1:
        raise ValidationError("并行上限至少为 1")
    c = replace(c, settings=settings, updated_at=uow.clock.now())
    uow.channels.save(c)
    logger.info("settings updated channel=%s", channel_id)
    return c


def add_seat(uow: ChannelUow, probe: EntityProbe, channel_id: str, spec: SeatSpec) -> Seat:
    c = get_channel(uow, channel_id)
    if any(s.entity_id == spec.entity_id for s in uow.seats.by_channel(channel_id)):
        raise ValidationError("同一个角色只能有一个席位", {"entity_id": spec.entity_id})
    order = max((s.sort_order for s in uow.seats.by_channel(channel_id)), default=0) + 1
    return _add_seat(uow, probe, c, spec, sort_order=order)


def delete_seat(uow: ChannelUow, seat_id: str) -> None:
    s = get_seat(uow, seat_id)
    if s.role == "driver":
        raise ValidationError("驱动席不能删除")
    if uow.seats.usage_count(seat_id) > 0:
        raise PreconditionFailed(
            ErrorCode.E_SEAT_IN_USE, "这个席位已经在戏里留下了痕迹，可改为不在场", {"seat_id": seat_id}
        )
    uow.seats.delete(seat_id)
    logger.info("seat deleted id=%s", seat_id)


def change_occupant(uow: ChannelUow, seat_id: str, occupant: Occupant) -> Seat:
    """换人不改任何历史事件——事件的 author 是 seat_id，不是占据者（P3）。"""
    s = get_seat(uow, seat_id)
    if s.role == "driver" and occupant.kind == "vacant":
        raise ValidationError("驱动席不能空着")
    if occupant.kind == "human" and occupant.principal_id is None:
        raise ValidationError("真人席位需要一个人")
    if occupant.kind == "agent" and occupant.persona_kind is None and s.role == "character":
        c = get_channel(uow, s.channel_id)
        occupant = replace(occupant, persona_kind=c.permissions.agent_persona_kind)
    s = replace(s, occupant=occupant)
    uow.seats.save(s)
    uow.collect(SeatChanged(channel_id=s.channel_id, seat_id=s.id))
    logger.info("seat occupant changed seat=%s kind=%s", seat_id, occupant.kind)
    return s


def seats(uow: ChannelUow, channel_id: str) -> list[Seat]:
    get_channel(uow, channel_id)
    return list(uow.seats.by_channel(channel_id))
