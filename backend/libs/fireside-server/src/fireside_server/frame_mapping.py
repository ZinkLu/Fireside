"""领域事件 → 实时帧（15-server.md §4.7 表，与 30-contracts/02-realtime.md 逐行对应）。

每帧 data 外层：``{ts, channel_id|world_id, branch_id?, act_id?, run_id?, payload}``。
payload 在广播器的工作任务里现查（事件只带 id，不带实体）。每种事件一个小处理函数，``FrameMapper.map`` 按类型分派。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fireside_kernel import events as ev
from fireside_kernel.ids import ChannelId, WorldId
from fireside_store import SqlRepositories

from fireside_server.broadcaster import (
    AUTHOR_ONLY,
    EVERYONE,
    Broadcaster,
    FrameSpec,
    Reducer,
    Topic,
    Viewer,
    Visibility,
)
from fireside_server.dto import event_dto, j, run_dto

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from fireside_media.application.common import MediaCommonService, MediaView

MediaLoader = Callable[[], Awaitable["MediaCommonService"]]

_Handler = Callable[[Any], Awaitable[list[FrameSpec]]]


def _env(topic: Topic, payload: object, **ids: str | None) -> dict[str, Any]:
    key = "channel_id" if topic[0] == "channel" else "world_id"
    out = {"ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"), key: topic[1], "payload": payload}
    out.update({k: v for k, v in ids.items() if v is not None})
    return out


def _seat_restricted_run(data: dict[str, Any], view: Viewer) -> dict[str, Any]:
    if view.is_author:
        return data
    p = dict(data["payload"])
    p.pop("plan", None)
    p.pop("usage", None)
    return {**data, "payload": p}


def _closed_reducer(member_seats: frozenset[str]) -> Reducer:
    def reduce(data: dict[str, Any], view: Viewer) -> dict[str, Any]:
        if view.is_author or view.seat_id in member_seats:
            return data
        return {**data, "payload": {**data["payload"], "sub_channel": None}}

    return reduce


def _channel(channel_id: ChannelId) -> Topic:
    return ("channel", channel_id)


def _world(world_id: WorldId) -> Topic:
    return ("world", world_id)


class FrameMapper:
    """把一条已提交的领域事件映射成零到多帧（查库补全 payload；可见性按 02-realtime.md）。"""

    def __init__(
        self, repos: SqlRepositories, broadcaster: Broadcaster, media_loader: MediaLoader | None = None
    ) -> None:
        self.repos, self.broadcaster = repos, broadcaster
        self.media_loader = media_loader
        self._handlers: dict[type[ev.DomainEvent], _Handler] = {
            ev.EventAppended: self._event_appended,
            ev.RunStarted: self._run_lifecycle,
            ev.RunSucceeded: self._run_lifecycle,
            ev.RunFailed: self._run_lifecycle,
            ev.RunCancelled: self._run_lifecycle,
            ev.RunProgressed: self._run_progressed,
            ev.RunAwaitingHuman: self._run_awaiting_human,
            ev.ActOpened: self._act_opened,
            ev.ActCommitted: self._act_committed,
            ev.ActDiscarded: self._act_discarded,
            ev.BranchCreated: self._branch_changed,
            ev.BranchUpdated: self._branch_changed,
            ev.CanonChanged: self._canon_changed,
            ev.SubChannelOpened: self._sub_channel_opened,
            ev.SubChannelClosed: self._sub_channel_closed,
            ev.SummaryReady: self._summary_ready,
            ev.CandidateDecided: self._candidate_decided,
            ev.ConflictResolved: self._conflict_resolved,
            ev.ReminderRaised: self._reminder_raised,
            ev.SeatChanged: self._seat_changed,
            ev.FactCreated: self._fact_changed,
            ev.FactTerminated: self._fact_changed,
            ev.UsageRecorded: self._usage_recorded,
            ev.ExportReady: self._export_ready,
            ev.ImportProgressed: self._import_progressed,
            ev.MediaAssetCreated: self._media_asset_changed,
            ev.MediaAssetUpdated: self._media_asset_changed,
            ev.MediaAssetArchived: self._media_asset_changed,
            ev.MediaBindingChanged: self._media_binding_changed,
            ev.GenerationProgressed: self._generation_changed,
            ev.GenerationSucceeded: self._generation_changed,
            ev.GenerationFailed: self._generation_changed,
            ev.GenerationCancelled: self._generation_changed,
            ev.VoiceLinesChanged: self._voice_lines_changed,
        }

    async def map(self, e: ev.DomainEvent) -> list[FrameSpec]:
        handler = self._handlers.get(type(e))
        if handler is None:
            return []
        return await handler(e)

    # -------------------------------------------------------------- 推演与稿纸
    async def _event_appended(self, e: ev.EventAppended) -> list[FrameSpec]:
        evt = await self.repos.events.get(e.event_id)
        if evt is None:
            return []
        act = await self.repos.acts.get(e.act_id)
        t = _channel(e.channel_id)
        data = _env(t, event_dto(evt), act_id=e.act_id, branch_id=act.branch_id if act else None, run_id=e.run_id)
        return [FrameSpec(t, e.name, data, Visibility("audience", seats=frozenset(e.audience_seat_ids)))]

    async def _run_lifecycle(
        self, e: ev.RunStarted | ev.RunSucceeded | ev.RunFailed | ev.RunCancelled
    ) -> list[FrameSpec]:
        r = await self.repos.runs.get(e.run_id)
        t = _channel(e.channel_id)
        payload = run_dto(r) if r else {"id": e.run_id}
        data = _env(t, payload, act_id=e.act_id, branch_id=e.branch_id, run_id=e.run_id)
        return [FrameSpec(t, e.name, data, EVERYONE, _seat_restricted_run)]

    async def _run_progressed(self, e: ev.RunProgressed) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        payload = {
            "cursor": {"phase_index": e.phase_index, "round": e.round, "seat_id": e.seat_id},
            "phase_scope": e.phase_scope,
            "round": e.round,
            "seat_id": e.seat_id,
        }
        data = _env(t, payload, act_id=e.act_id, branch_id=e.branch_id, run_id=e.run_id)
        return [FrameSpec(t, e.name, data, EVERYONE)]

    async def _run_awaiting_human(self, e: ev.RunAwaitingHuman) -> list[FrameSpec]:
        r = await self.repos.runs.get(e.run_id)
        options = list(r.awaiting.options) if r and r.awaiting else ["skip", "let_agent"]
        t = _channel(e.channel_id)
        data = _env(
            t, {"seat_id": e.seat_id, "options": options}, act_id=e.act_id, branch_id=e.branch_id, run_id=e.run_id
        )
        return [FrameSpec(t, e.name, data, Visibility("seat_or_author", seats=frozenset({e.seat_id})))]

    # -------------------------------------------------------------- 幕与版本线
    async def _act_opened(self, e: ev.ActOpened) -> list[FrameSpec]:
        act, rec = await self.repos.acts.get(e.act_id), await self.repos.act_records.get(e.act_id)
        t = _channel(e.channel_id)
        payload = {"act": j(act), "record": j(rec), "reason": e.reason}
        return [FrameSpec(t, e.name, _env(t, payload, act_id=e.act_id, branch_id=e.branch_id), AUTHOR_ONLY)]

    async def _act_committed(self, e: ev.ActCommitted) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        payload = j(await self.repos.acts.get(e.act_id))
        return [FrameSpec(t, e.name, _env(t, payload, act_id=e.act_id, branch_id=e.branch_id), EVERYONE)]

    async def _act_discarded(self, e: ev.ActDiscarded) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        return [FrameSpec(t, e.name, _env(t, {"act_id": e.act_id}, act_id=e.act_id, branch_id=e.branch_id), EVERYONE)]

    async def _branch_changed(self, e: ev.BranchCreated | ev.BranchUpdated) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        payload = j(await self.repos.branches.get(e.branch_id))
        return [FrameSpec(t, e.name, _env(t, payload, branch_id=e.branch_id), AUTHOR_ONLY)]

    async def _canon_changed(self, e: ev.CanonChanged) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        return [FrameSpec(t, e.name, _env(t, {"branch_id": e.branch_id}), EVERYONE)]

    async def _summary_ready(self, e: ev.SummaryReady) -> list[FrameSpec]:
        rec = await self.repos.act_records.get(e.act_id)
        t = _channel(e.channel_id)
        return [FrameSpec(t, e.name, _env(t, j(rec.summary) if rec else None, act_id=e.act_id), AUTHOR_ONLY)]

    # -------------------------------------------------------------- 私下场次与席位
    async def _sub_channel_opened(self, e: ev.SubChannelOpened) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        payload = j(await self.repos.sub_channels.get(e.sub_channel_id))
        vis = Visibility("members_or_author", seats=frozenset(e.member_seat_ids))
        return [FrameSpec(t, e.name, _env(t, payload, act_id=e.act_id), vis)]

    async def _sub_channel_closed(self, e: ev.SubChannelClosed) -> list[FrameSpec]:
        summary = await self.repos.events.get(e.summary_event_id) if e.summary_event_id else None
        payload = {
            "sub_channel": j(await self.repos.sub_channels.get(e.sub_channel_id)),
            "summary_event": event_dto(summary) if summary else None,
        }
        t = _channel(e.channel_id)
        vis = Visibility("audience", seats=frozenset(e.member_seat_ids) | frozenset(e.summary_audience_seat_ids))
        return [
            FrameSpec(t, e.name, _env(t, payload, act_id=e.act_id), vis, _closed_reducer(frozenset(e.member_seat_ids)))
        ]

    async def _seat_changed(self, e: ev.SeatChanged) -> list[FrameSpec]:
        s = await self.repos.seats.get(e.seat_id)
        t = _channel(e.channel_id)
        payload = {"id": e.seat_id, "occupant": {"kind": s.occupant.kind} if s else None}
        return [FrameSpec(t, e.name, _env(t, payload), EVERYONE)]

    # -------------------------------------------------------------- 整理与提醒
    async def _candidate_decided(self, e: ev.CandidateDecided) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        payload = {"candidate_id": e.candidate_id, "status": e.status}
        return [FrameSpec(t, e.name, _env(t, payload, act_id=e.act_id), AUTHOR_ONLY)]

    async def _conflict_resolved(self, e: ev.ConflictResolved) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        payload = {"conflict_id": e.conflict_id, "choice": e.choice}
        return [FrameSpec(t, e.name, _env(t, payload, act_id=e.act_id), AUTHOR_ONLY)]

    async def _reminder_raised(self, e: ev.ReminderRaised) -> list[FrameSpec]:
        t = _channel(e.channel_id)
        return [FrameSpec(t, e.name, _env(t, {"reminder_id": e.reminder_id}, act_id=e.act_id), AUTHOR_ONLY)]

    # -------------------------------------------------------------- 设定（按知情范围）
    async def _fact_changed(self, e: ev.FactCreated | ev.FactTerminated) -> list[FrameSpec]:
        vis = Visibility("knowledge", scope=e.knowledge_scope, known_by=frozenset(e.known_by))
        payload = {
            "fact_id": e.fact_id,
            "layer": e.layer if isinstance(e, ev.FactCreated) else None,
            "termination_id": e.termination_id if isinstance(e, ev.FactTerminated) else None,
        }
        topics = [_channel(e.channel_id)] if e.channel_id else []
        topics.append(_world(e.world_id))
        return [FrameSpec(t, e.name, _env(t, payload), vis) for t in topics]

    # -------------------------------------------------------------- 用量、导入导出、素材
    async def _usage_recorded(self, e: ev.UsageRecorded) -> list[FrameSpec]:
        if e.channel_id:  # 高频：合并发送，不进返回值
            t = _channel(e.channel_id)
            payload = {"act_id": e.act_id, "branch_id": e.branch_id, "cost_usd_micros": e.cost_usd_micros}
            self.broadcaster.emit(t, e.name, _env(t, payload), AUTHOR_ONLY, coalesce=True)
        return []

    async def _export_ready(self, e: ev.ExportReady) -> list[FrameSpec]:
        if e.channel_id:
            t = _channel(e.channel_id)
        elif e.world_id:
            t = _world(e.world_id)
        else:
            return []
        return [FrameSpec(t, e.name, _env(t, {"export_id": e.export_id, "status": e.status}), AUTHOR_ONLY)]

    async def _import_progressed(self, e: ev.ImportProgressed) -> list[FrameSpec]:
        if not e.world_id:
            return []
        t = _world(e.world_id)
        payload = {"job_id": e.import_id, "done": e.done, "total": e.total, "stage": e.stage}
        return [FrameSpec(t, e.name, _env(t, payload), AUTHOR_ONLY)]

    async def _media_asset_changed(
        self, e: ev.MediaAssetCreated | ev.MediaAssetUpdated | ev.MediaAssetArchived
    ) -> list[FrameSpec]:
        if not e.world_id:
            return []
        t = _world(e.world_id)
        allowed: set[tuple[str, str | None]] = set()
        if self.media_loader is not None:
            common = await self.media_loader()
            for seat_id, view in await self._media_views(e.world_id):
                if e.asset_id in await common.visible_assets(e.world_id, view):
                    allowed.add((seat_id, view.entity_id))

        def reduce(data: dict[str, Any], viewer: Viewer) -> dict[str, Any] | None:
            if viewer.is_author or (viewer.seat_id, viewer.entity_id) in allowed:
                return data
            return None

        return [FrameSpec(t, e.name, _env(t, {"asset_id": e.asset_id}), EVERYONE, reduce)]

    async def _media_views(self, world_id: WorldId) -> list[tuple[str, MediaView]]:
        from fireside_media.application.common import MediaView

        out: list[tuple[str, MediaView]] = []
        for channel in await self.repos.channels.list(world_id=world_id):
            timeline = await self.repos.timelines.get(channel.id)
            branch = (
                await self.repos.branches.get(timeline.canon_branch_id)
                if timeline and timeline.canon_branch_id
                else None
            )
            act_id = (branch.draft_act_id or branch.tip_act_id) if branch else None
            for seat in await self.repos.seats.by_channel(channel.id):
                out.append((seat.id, MediaView.role(seat.entity_id, channel_id=channel.id, act_id=act_id)))
        return out

    async def _media_binding_changed(self, e: ev.MediaBindingChanged) -> list[FrameSpec]:
        t = _world(e.world_id)
        payload = {
            "target": {"kind": e.target_kind, "id": e.target_id},
            "slot": e.slot,
            "old": e.old_binding_id,
            "new": e.new_binding_id,
        }
        permissions: dict[tuple[str | None, str | None], tuple[bool, bool]] = {}
        if self.media_loader is not None:
            common = await self.media_loader()
            for seat_id, view in await self._media_views(e.world_id):
                lineage = await common.lineage_for(view.act_id)
                target_visible = (e.target_kind != "channel" or e.target_id == view.channel_id) and (
                    e.target_kind != "act" or e.target_id in lineage
                )
                if e.target_kind == "fact":
                    known = await common.known_fact_ids(e.world_id, view.channel_id, lineage, view.entity_id)
                    target_visible = e.target_id in known
                old_visible = (
                    bool(e.old_binding_id)
                    and target_visible
                    and (e.old_knowledge_scope in (None, "common") or view.entity_id in e.old_known_by)
                )
                new_visible = (
                    bool(e.new_binding_id)
                    and target_visible
                    and (e.new_knowledge_scope in (None, "common") or view.entity_id in e.new_known_by)
                )
                permissions[(seat_id, view.entity_id)] = old_visible, new_visible

        def reduce(data: dict[str, Any], viewer: Viewer) -> dict[str, Any] | None:
            if viewer.is_author:
                return data
            old_visible, new_visible = permissions.get((viewer.seat_id, viewer.entity_id), (False, False))
            if not old_visible and not new_visible:
                return None
            return {
                **data,
                "payload": {
                    **payload,
                    "old": e.old_binding_id if old_visible else None,
                    "new": e.new_binding_id if new_visible else None,
                },
            }

        return [FrameSpec(t, e.name, _env(t, payload), EVERYONE, reduce)]

    async def _generation_changed(
        self, e: ev.GenerationProgressed | ev.GenerationSucceeded | ev.GenerationFailed | ev.GenerationCancelled
    ) -> list[FrameSpec]:
        t = _world(e.world_id)
        payload = {k: v for k, v in e.__dict__.items() if k not in ("event_id", "occurred_at")}
        return [FrameSpec(t, e.name, _env(t, payload), AUTHOR_ONLY)]

    async def _voice_lines_changed(self, e: ev.VoiceLinesChanged) -> list[FrameSpec]:
        """配音状态变了：只是让客户端重取配音列表的信号；角色只收到自己在受众里的那些记录的 id。"""
        t = _channel(e.channel_id)
        audiences = {evt.id: frozenset(evt.audience_seat_ids) for evt in await self.repos.events.get_many(e.event_ids)}
        seats = frozenset(seat for audience in audiences.values() for seat in audience)

        def reduce(data: dict[str, Any], viewer: Viewer) -> dict[str, Any] | None:
            if viewer.is_author:
                return data
            visible = [i for i in e.event_ids if viewer.seat_id in audiences.get(i, frozenset())]
            return {**data, "payload": {"event_ids": visible}} if visible else None

        payload = {"event_ids": list(e.event_ids)}
        return [FrameSpec(t, e.name, _env(t, payload), Visibility("audience", seats=seats), reduce)]


__all__ = ["FrameMapper"]
