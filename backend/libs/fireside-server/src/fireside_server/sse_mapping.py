"""领域事件 → SSE 帧（15-server.md §4.7 表，与 30-contracts/02-sse-events.md 逐行对应）。

每帧 data 外层：``{ts, channel_id|world_id, branch_id?, act_id?, run_id?, payload}``。
payload 在发布线程里用只读 UoW 现查（事件只带 id，不带实体）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fireside_kernel import events as ev

from fireside_server.dto import event_dto, j, run_dto
from fireside_server.sse import AUTHOR_ONLY, EVERYONE, Viewer, Visibility

logger = logging.getLogger(__name__)

Spec = tuple[tuple[str, str], str, dict[str, Any], Visibility, Any]


def _env(topic: tuple[str, str], payload: Any, **ids: Any) -> dict[str, Any]:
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


def _closed_reducer(member_seats: frozenset[str]) -> Callable[[dict[str, Any], Viewer], dict[str, Any]]:
    def reduce(data: dict[str, Any], view: Viewer) -> dict[str, Any]:
        if view.is_author or view.seat_id in member_seats:
            return data
        return {**data, "payload": {**data["payload"], "sub_channel": None}}

    return reduce


def make_mapper(uow_factory: Callable[..., Any], broadcaster: Any) -> Callable[[ev.DomainEvent], list[Spec]]:
    def world_of_channel(u: Any, channel_id: str | None) -> str | None:
        if not channel_id:
            return None
        c = u.channels.get(channel_id)
        return c.world_id if c else None

    def mapper(e: ev.DomainEvent) -> list[Spec]:
        out: list[Spec] = []
        with uow_factory(readonly=True) as u:
            if isinstance(e, ev.EventAppended):
                evt = u.events.get(e.event_id)
                if evt is None:
                    return out
                branch = getattr(u.acts.get(e.act_id), "branch_id", None)
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, event_dto(evt), act_id=e.act_id, branch_id=branch, run_id=e.run_id),
                        Visibility("audience", seats=frozenset(e.audience_seat_ids)),
                        None,
                    )
                )
            elif isinstance(e, (ev.RunStarted, ev.RunSucceeded, ev.RunFailed, ev.RunCancelled)):
                r = u.runs.get(e.run_id)
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(
                            topic,
                            run_dto(r) if r else {"id": e.run_id},
                            act_id=e.act_id,
                            branch_id=e.branch_id,
                            run_id=e.run_id,
                        ),
                        EVERYONE,
                        _seat_restricted_run,
                    )
                )
            elif isinstance(e, ev.RunProgressed):
                topic = ("channel", e.channel_id)
                payload = {
                    "cursor": {"phase_index": e.phase_index, "round": e.round, "seat_id": e.seat_id},
                    "phase_scope": e.phase_scope,
                    "round": e.round,
                    "seat_id": e.seat_id,
                }
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, payload, act_id=e.act_id, branch_id=e.branch_id, run_id=e.run_id),
                        EVERYONE,
                        None,
                    )
                )
            elif isinstance(e, ev.RunAwaitingHuman):
                topic = ("channel", e.channel_id)
                r = u.runs.get(e.run_id)
                options = list(r.awaiting.options) if r and r.awaiting else ["skip", "let_agent"]
                out.append(
                    (
                        topic,
                        e.name,
                        _env(
                            topic,
                            {"seat_id": e.seat_id, "options": options},
                            act_id=e.act_id,
                            branch_id=e.branch_id,
                            run_id=e.run_id,
                        ),
                        Visibility("seat_or_author", seats=frozenset({e.seat_id})),
                        None,
                    )
                )
            elif isinstance(e, ev.ActOpened):
                topic = ("channel", e.channel_id)
                act, rec = u.acts.get(e.act_id), u.act_records.get(e.act_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(
                            topic,
                            {"act": j(act), "record": j(rec), "reason": e.reason},
                            act_id=e.act_id,
                            branch_id=e.branch_id,
                        ),
                        AUTHOR_ONLY,
                        None,
                    )
                )
            elif isinstance(e, ev.ActCommitted):
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, j(u.acts.get(e.act_id)), act_id=e.act_id, branch_id=e.branch_id),
                        EVERYONE,
                        None,
                    )
                )
            elif isinstance(e, ev.ActDiscarded):
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, {"act_id": e.act_id}, act_id=e.act_id, branch_id=e.branch_id),
                        EVERYONE,
                        None,
                    )
                )
            elif isinstance(e, (ev.BranchCreated, ev.BranchUpdated)):
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, j(u.branches.get(e.branch_id)), branch_id=e.branch_id),
                        AUTHOR_ONLY,
                        None,
                    )
                )
            elif isinstance(e, ev.CanonChanged):
                topic = ("channel", e.channel_id)
                out.append((topic, e.name, _env(topic, {"branch_id": e.branch_id}), EVERYONE, None))
            elif isinstance(e, ev.SubChannelOpened):
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, j(u.sub_channels.get(e.sub_channel_id)), act_id=e.act_id),
                        Visibility("members_or_author", seats=frozenset(e.member_seat_ids)),
                        None,
                    )
                )
            elif isinstance(e, ev.SubChannelClosed):
                topic = ("channel", e.channel_id)
                summary = u.events.get(e.summary_event_id) if e.summary_event_id else None
                payload = {
                    "sub_channel": j(u.sub_channels.get(e.sub_channel_id)),
                    "summary_event": event_dto(summary) if summary else None,
                }
                seats = frozenset(e.member_seat_ids) | frozenset(e.summary_audience_seat_ids)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, payload, act_id=e.act_id),
                        Visibility("audience", seats=seats),
                        _closed_reducer(frozenset(e.member_seat_ids)),
                    )
                )
            elif isinstance(e, ev.SummaryReady):
                topic = ("channel", e.channel_id)
                rec = u.act_records.get(e.act_id)
                out.append(
                    (topic, e.name, _env(topic, j(rec.summary) if rec else None, act_id=e.act_id), AUTHOR_ONLY, None)
                )
            elif isinstance(e, ev.CandidateDecided):
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, {"candidate_id": e.candidate_id, "status": e.status}, act_id=e.act_id),
                        AUTHOR_ONLY,
                        None,
                    )
                )
            elif isinstance(e, ev.ConflictResolved):
                topic = ("channel", e.channel_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, {"conflict_id": e.conflict_id, "choice": e.choice}, act_id=e.act_id),
                        AUTHOR_ONLY,
                        None,
                    )
                )
            elif isinstance(e, ev.ReminderRaised):
                topic = ("channel", e.channel_id)
                out.append(
                    (topic, e.name, _env(topic, {"reminder_id": e.reminder_id}, act_id=e.act_id), AUTHOR_ONLY, None)
                )
            elif isinstance(e, ev.SeatChanged):
                topic = ("channel", e.channel_id)
                s = u.seats.get(e.seat_id)
                out.append(
                    (
                        topic,
                        e.name,
                        _env(topic, {"id": e.seat_id, "occupant": {"kind": s.occupant.kind} if s else None}),
                        EVERYONE,
                        None,
                    )
                )
            elif isinstance(e, (ev.FactCreated, ev.FactTerminated)):
                vis = Visibility("knowledge", scope=e.knowledge_scope, known_by=frozenset(e.known_by))
                payload = {
                    "fact_id": e.fact_id,
                    "layer": e.layer if isinstance(e, ev.FactCreated) else None,
                    "termination_id": getattr(e, "termination_id", None),
                }
                if e.channel_id:
                    t = ("channel", e.channel_id)
                    out.append((t, e.name, _env(t, payload), vis, None))
                t = ("world", e.world_id)
                out.append((t, e.name, _env(t, payload), vis, None))
            elif isinstance(e, ev.UsageRecorded):
                if e.channel_id:
                    t = ("channel", e.channel_id)
                    payload = {"act_id": e.act_id, "branch_id": e.branch_id, "cost_usd_micros": e.cost_usd_micros}
                    broadcaster.emit(t, e.name, _env(t, payload), AUTHOR_ONLY, coalesce=True)
            elif isinstance(e, ev.ExportReady):
                world = e.world_id or world_of_channel(u, e.channel_id)
                topic = ("channel", e.channel_id) if e.channel_id else ("world", world or "")
                out.append(
                    (topic, e.name, _env(topic, {"export_id": e.export_id, "status": e.status}), AUTHOR_ONLY, None)
                )
            elif isinstance(e, ev.ImportProgressed):
                if e.world_id:
                    t = ("world", e.world_id)
                    out.append(
                        (
                            t,
                            e.name,
                            _env(t, {"job_id": e.import_id, "done": e.done, "total": e.total, "stage": e.stage}),
                            AUTHOR_ONLY,
                            None,
                        )
                    )
            elif isinstance(e, (ev.MediaAssetCreated, ev.MediaAssetUpdated, ev.MediaAssetArchived)):
                if e.world_id:
                    t = ("world", e.world_id)
                    out.append((t, e.name, _env(t, {"asset_id": e.asset_id}), AUTHOR_ONLY, None))
            elif isinstance(e, ev.MediaBindingChanged):
                t = ("world", e.world_id)
                out.append(
                    (
                        t,
                        e.name,
                        _env(
                            t,
                            {
                                "target": {"kind": e.target_kind, "id": e.target_id},
                                "slot": e.slot,
                                "old": e.old_binding_id,
                                "new": e.new_binding_id,
                            },
                        ),
                        AUTHOR_ONLY,
                        None,
                    )
                )
            elif isinstance(
                e, (ev.GenerationProgressed, ev.GenerationSucceeded, ev.GenerationFailed, ev.GenerationCancelled)
            ):
                t = ("world", e.world_id)
                payload = {k: v for k, v in e.__dict__.items() if k not in ("event_id", "occurred_at")}
                out.append((t, e.name, _env(t, payload), AUTHOR_ONLY, None))
        return out

    return mapper
