"""剧本 / 牌局、权限矩阵、设置、席位、稿纸（30-contracts/01-rest-api.md §4）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from fireside_channel.application.channels import SeatSpec
from fireside_channel.domain.event_graph import (
    EDGE_KINDS,
    EventGraphDirection,
    EventGraphEdgeKind,
    EventGraphEntity,
    EventGraphOptions,
    EventGraphSearchContext,
    EventGraphView,
)
from fireside_channel.domain.model import Channel, ChannelSettings, EventKind, Occupant, PlayerPersona
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_kernel.errors import NotFound, ValidationError, VisibilityDenied
from fireside_kernel.ids import ActId, BranchId, ChannelId, EntityId, PrincipalId, SeatId, ThemeTemplateId, WorldId
from fireside_llm import UsageQuery
from fireside_store import SqlRepositories
from fireside_store.codec import from_jsonable
from fireside_timeline.domain.model import Act
from pydantic import BaseModel, Field

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    author_view,
    channel_query_service,
    channel_service,
    composition_service,
    ensure_view_channel,
    get_container,
    read,
    repo_entity_probe,
    timeline_service,
    view_dep,
    write,
)
from fireside_server.dto import event_dto, j, seat_dto

if TYPE_CHECKING:
    from fireside_channel.application import ChannelQueryService, ChannelService
    from fireside_rehearsal.application import RepoEntityProbe
    from fireside_timeline.application import TimelineService

    from fireside_server.composition import CompositionService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["channels"])


class OccupantIn(BaseModel):
    kind: Literal["agent", "human", "vacant"] = "agent"
    principal_id: PrincipalId | None = None
    persona_kind: Literal["character", "player"] | None = None
    player_persona: dict[str, Any] | None = None

    def to_occupant(self, default_principal: PrincipalId | None) -> Occupant:
        return Occupant(
            kind=self.kind,
            principal_id=self.principal_id or (default_principal if self.kind == "human" else None),
            persona_kind=self.persona_kind,
            player_persona=PlayerPersona(**self.player_persona) if self.player_persona else None,
        )


class SeatIn(BaseModel):
    entity_id: EntityId
    occupant: OccupantIn | Literal["agent", "human", "vacant"] | None = None


class ChannelIn(BaseModel):
    world_id: WorldId
    title: str
    preset: Literal["screenwriter", "trpg", "custom"] | None = "screenwriter"
    permissions: dict[str, Any] | None = None
    seats: list[SeatIn] = Field(default_factory=list)
    settings: dict[str, Any] | None = None
    theme_template_id: ThemeTemplateId | None = Field(default=None, max_length=100)


class ChannelPatch(BaseModel):
    title: str | None = None
    status: Literal["active", "completed", "archived"] | None = None


class OccupantPatch(BaseModel):
    occupant: OccupantIn


def _occ(spec: SeatIn, principal: PrincipalId | None) -> Occupant | None:
    if spec.occupant is None:
        return None
    if isinstance(spec.occupant, str):
        return OccupantIn(kind=spec.occupant).to_occupant(principal)
    return spec.occupant.to_occupant(principal)


async def _summary(u: SqlRepositories, c: Channel) -> dict[str, Any]:
    t = await u.timelines.get(c.id)
    branches = list(await u.branches.by_channel(c.id))
    canon = next((b for b in branches if t and b.id == t.canon_branch_id), None)
    depth = (await u.acts.depth_of([canon.tip_act_id])).get(canon.tip_act_id, 0) if canon and canon.tip_act_id else 0
    try:
        usage = j(await u.usage.aggregate(UsageQuery(channel_id=c.id)))
    except Exception:  # noqa: BLE001
        usage = None
    key_acts = await u.act_records.count_key_acts(c.id)
    return {
        **j(c),
        "canon_branch_id": t.canon_branch_id if t else None,
        "canon_depth": depth,
        "branch_count": len(branches),
        "active_branch_count": len([b for b in branches if b.status == "active"]),
        "key_act_count": key_acts,
        "usage": usage,
    }


@router.get("/channels", operation_id="channels_list")
async def list_channels(
    world: WorldId | None = None,
    include_archived: bool = False,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    async with read(c) as u:
        return [await _summary(u, x) for x in await u.channels.list(world_id=world, include_archived=include_archived)]


@router.post("/channels", status_code=201, operation_id="channels_create")
async def create_channel(
    body: ChannelIn,
    c: Container = Depends(get_container),
    composition: CompositionService = Depends(composition_service),
    view: View = Depends(author_view),
) -> dict[str, Any]:
    matrix = from_jsonable(PermissionMatrix, body.permissions) if body.permissions else None
    settings = from_jsonable(ChannelSettings, body.settings) if body.settings else None
    async with write(c) as u:
        ch_ = await composition.create_channel_with_timeline(
            world_id=body.world_id,
            title=body.title,
            preset=None if matrix else body.preset,
            matrix=matrix,
            seats=[SeatSpec(entity_id=s.entity_id, occupant=_occ(s, view.principal_id)) for s in body.seats],
            settings=settings,
            owner_principal_id=view.principal_id,
            trpg_enabled=c.config.policy.trpg_enabled,
            theme_template_id=body.theme_template_id,
        )
        out = await _summary(u, ch_)
    return out


@router.get("/channels/{channel_id}", operation_id="channels_get")
async def get_channel(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    ensure_view_channel(view, channel_id)
    async with read(c) as u:
        ch_ = await channels.get_channel(channel_id)
        out = await _summary(u, ch_)
    if not view.is_author:
        out.pop("usage", None)
        out.pop("settings", None)
    return out


@router.patch("/channels/{channel_id}", operation_id="channels_update")
async def update_channel(
    channel_id: ChannelId,
    body: ChannelPatch,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        return await _summary(u, await channels.update_channel(channel_id, title=body.title, status=body.status))


@router.delete("/channels/{channel_id}", operation_id="channels_delete")
async def archive_channel(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        return await _summary(u, await channels.archive_channel(channel_id))


@router.get("/channels/{channel_id}/permissions", operation_id="channels_permissions")
async def get_permissions(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        return j((await channels.get_channel(channel_id)).permissions)


@router.put("/channels/{channel_id}/permissions", operation_id="channels_permissions_update")
async def put_permissions(
    channel_id: ChannelId,
    body: dict[str, Any],
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    from fireside_kernel.errors import ErrorCode, PreconditionFailed

    matrix = from_jsonable(PermissionMatrix, body)
    if not c.config.policy.trpg_enabled and matrix.adjudication:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "跑团模式尚未在本安装开放")
    async with write(c) as u:
        drafts = [b.draft_act_id for b in await u.branches.by_channel(channel_id) if b.draft_act_id]
        for d in drafts:
            if await u.runs.active_for_act(d):
                raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "有一条故事线正在推演，结束后再改模式")
        return j((await channels.update_permissions(channel_id, matrix, draft_act_ids=drafts)).permissions)


@router.get("/channels/{channel_id}/settings", operation_id="channels_settings")
async def get_settings(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        return j((await channels.get_channel(channel_id)).settings)


@router.put("/channels/{channel_id}/settings", operation_id="channels_settings_update")
async def put_settings(
    channel_id: ChannelId,
    body: dict[str, Any],
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j((await channels.update_settings(channel_id, from_jsonable(ChannelSettings, body))).settings)


@router.get("/channels/{channel_id}/seats", operation_id="channels_seats")
async def list_seats(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    view: View = Depends(view_dep),
) -> list[dict[str, Any]]:
    ensure_view_channel(view, channel_id)
    async with read(c) as u:
        seats = await channels.seats(channel_id)
        ents = {e.id: e for e in await u.entities.by_ids([s.entity_id for s in seats if s.entity_id])}
    return [seat_dto(s, ents.get(s.entity_id) if s.entity_id else None, restricted=not view.is_author) for s in seats]


@router.post("/channels/{channel_id}/seats", status_code=201, operation_id="channels_seats_create")
async def add_seat(
    channel_id: ChannelId,
    body: SeatIn,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    probe: RepoEntityProbe = Depends(repo_entity_probe),
    view: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        s = await channels.add_seat(
            probe,
            channel_id,
            SeatSpec(entity_id=body.entity_id, occupant=_occ(body, view.principal_id)),
        )
        e = await u.entities.get(s.entity_id) if s.entity_id else None
    return seat_dto(s, e)


@router.patch("/seats/{seat_id}", operation_id="channels_seats_update")
async def change_occupant(
    seat_id: SeatId,
    body: OccupantPatch,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with write(c) as u:
        seat = await u.seats.get(seat_id)
        if seat is None:
            raise NotFound("seat", seat_id)
        if not view.is_author:
            # 角色视图下只允许把自己的席位换回 Agent（15-server.md §4.3 写白名单）
            if view.seat_id != seat_id or body.occupant.kind != "agent":
                raise VisibilityDenied("先回到作者视图")
        s = await channels.change_occupant(seat_id, body.occupant.to_occupant(view.principal_id))
        e = await u.entities.get(s.entity_id) if s.entity_id else None
    return seat_dto(s, e)


@router.delete("/seats/{seat_id}", status_code=204, operation_id="channels_seats_delete")
async def delete_seat(
    seat_id: SeatId,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        await channels.delete_seat(seat_id)
    return Response(status_code=204)


@dataclass(frozen=True)
class _ScreenWindow:
    ids: list[ActId]
    has_more: bool
    before_depth: int | None
    total_acts: int


def _screen_window(
    lineage: Sequence[Act],
    from_act: ActId | None,
    to_act: ActId | None,
    before_depth: int | None,
    limit_acts: int | None,
    focus_act_id: ActId | None,
) -> _ScreenWindow:
    ids = [act.id for act in lineage]
    if from_act and from_act in ids:
        ids = ids[ids.index(from_act) :]
    if to_act and to_act in ids:
        ids = ids[: ids.index(to_act) + 1]
    depths = {act.id: act.depth for act in lineage}
    total_acts = len(ids)
    if before_depth is not None:
        ids = [act_id for act_id in ids if depths[act_id] < before_depth]
    available = list(ids)
    if focus_act_id is not None:
        if focus_act_id not in ids:
            raise NotFound("act", focus_act_id)
        if limit_acts is not None:
            end = min(len(ids), ids.index(focus_act_id) + 1 + limit_acts // 2)
            ids = ids[max(0, end - limit_acts) : end]
    elif limit_acts is not None:
        ids = ids[-limit_acts:]
    return _ScreenWindow(
        ids=ids,
        has_more=bool(ids and available.index(ids[0]) > 0),
        before_depth=depths[ids[0]] if ids else None,
        total_acts=total_acts,
    )


@router.get("/channels/{channel_id}/screen", operation_id="channels_screen")
async def screen(
    channel_id: ChannelId,
    branch: BranchId | None = None,
    from_act: ActId | None = None,
    to_act: ActId | None = None,
    before_depth: int | None = Query(default=None, ge=0),
    limit_acts: int | None = Query(default=None, ge=1, le=100),
    focus_act_id: ActId | None = None,
    c: Container = Depends(get_container),
    timeline: TimelineService = Depends(timeline_service),
    queries: ChannelQueryService = Depends(channel_query_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    """事件流（稿纸）。角色视图走 ``visible_events``——服务端裁决（INV-1、A9）。"""
    ensure_view_channel(view, channel_id)
    async with read(c) as u:
        t = await timeline.get_timeline(channel_id)
        branch_id = branch or t.canon_branch_id
        if branch_id is None:
            raise NotFound("branch", channel_id)
        b = await timeline.get_branch(branch_id)
        if b.channel_id != channel_id:
            raise NotFound("branch", branch_id)
        lineage = await timeline.branch_lineage(branch_id)
        window = _screen_window(lineage, from_act, to_act, before_depth, limit_acts, focus_act_id)
        ids = window.ids
        acts = {a.id: a for a in lineage}
        groups = await queries.screen(ids, as_seat=None if view.is_author else view.seat_id)
        records = await u.act_records.by_ids(ids)
    out = []
    for g in groups:
        a = acts[g.act_id]
        rec = records.get(g.act_id)
        item: dict[str, Any] = {"act": j(a), "events": [event_dto(e) for e in g.events]}
        if view.is_author and rec is not None:
            item["is_key_act"] = rec.is_key_act
            item["present_seat_ids"] = list(rec.present_seat_ids)
        out.append(item)
    return {
        "branch_id": branch_id,
        "acts": out,
        "window": {"has_more": window.has_more, "before_depth": window.before_depth, "total_acts": window.total_acts},
    }


@router.get("/channels/{channel_id}/event-graph", operation_id="channels_event_graph", response_model=EventGraphView)
async def event_graph(
    channel_id: ChannelId,
    branch: BranchId | None = None,
    focus: str | None = None,
    hops: int = Query(default=1, ge=0, le=3),
    direction: EventGraphDirection = "both",
    edge_kinds: list[EventGraphEdgeKind] | None = Query(default=None),
    from_depth: int | None = Query(default=None, ge=0),
    to_depth: int | None = Query(default=None, ge=0),
    limit: int = Query(default=160, ge=1, le=300),
    q: str | None = Query(default=None, max_length=500),
    kind: EventKind | None = None,
    author: str | None = None,
    c: Container = Depends(get_container),
    channels: ChannelService = Depends(channel_service),
    timeline: TimelineService = Depends(timeline_service),
    queries: ChannelQueryService = Depends(channel_query_service),
    view: View = Depends(view_dep),
) -> EventGraphView:
    """当前线（包含草稿）的可见事件图；先后 / 参与 / 明确关系分别表达，不推断因果。"""
    ensure_view_channel(view, channel_id)
    if from_depth is not None and to_depth is not None and from_depth > to_depth:
        raise ValidationError("起始幕不能晚于结束幕")
    async with read(c) as u:
        channel = await channels.get_channel(channel_id)
        timeline_state = await timeline.get_timeline(channel_id)
        branch_id = branch or timeline_state.canon_branch_id
        if branch_id is None:
            raise NotFound("branch", channel_id)
        selected_branch = await timeline.get_branch(branch_id)
        if selected_branch.channel_id != channel_id:
            raise NotFound("branch", branch_id)
        lineage = await timeline.branch_lineage(branch_id)
        entities = await u.entities.list(channel.world_id, include_archived=True)
        seats = await u.seats.by_channel(channel_id)
        entity_names = {entity.id: entity.name for entity in entities}
        driver_label = channel.permissions.driver_label or "驱动席"
        author_names: dict[str, str] = {
            seat.id: driver_label
            if seat.role == "driver"
            else entity_names.get(seat.entity_id, "未命名席位")
            if seat.entity_id
            else "未命名席位"
            for seat in seats
        }
        author_names.update({"role:driver": driver_label, "role:system": "系统"})
        return await queries.event_graph(
            branch_id=branch_id,
            act_ids=[act.id for act in lineage],
            depth_of={act.id: act.depth for act in lineage},
            entities=[
                EventGraphEntity(id=entity.id, name=entity.name, kind=entity.kind, avatar_ref=entity.avatar_ref)
                for entity in entities
            ],
            entity_of_seat={seat.id: seat.entity_id for seat in seats if seat.entity_id is not None},
            as_seat=None if view.is_author else view.seat_id,
            options=EventGraphOptions(
                focus=focus,
                hops=hops,
                direction=direction,
                edge_kinds=tuple(edge_kinds) if edge_kinds is not None else EDGE_KINDS,
                from_depth=from_depth,
                to_depth=to_depth,
                limit=limit,
                q=q,
                kind=kind,
                author=author,
            ),
            search_context=EventGraphSearchContext(
                act_text={
                    act.id: tuple(
                        value
                        for value in (
                            act.title,
                            act.scene.time if act.scene else None,
                            act.scene.place if act.scene else None,
                        )
                        if value is not None
                    )
                    for act in lineage
                },
                author_names=author_names,
            ),
        )


@router.get("/channels/{channel_id}/usage", operation_id="channels_usage")
async def channel_usage(
    channel_id: ChannelId,
    branch: BranchId | None = None,
    act: ActId | None = None,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c) as u:
        return j(await u.usage.aggregate(UsageQuery(channel_id=channel_id, branch_id=branch, act_id=act)))
