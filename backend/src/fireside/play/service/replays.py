"""Export the recorded events available from the selected perspective."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError

from fireside.store.repos.agents import SqlAgentTraceRepository
from fireside.store.repos.games import (
    SqlGameEventRepository,
    SqlGameRepository,
    SqlGameStateRepository,
    SqlKnowledgeRepository,
    SqlSeatRepository,
)
from fireside.store.repos.rules import SqlRuleRepository
from fireside_models.agents import AgentTrace
from fireside_models.ids import GameId, SeatId
from fireside_models.play import GameEvent, ReplayView, Seat

if TYPE_CHECKING:
    from fireside.module.service.modules import ModuleService

_SECRET_KEYS = re.compile(
    r"^(?:api[_-]?key|access[_-]?token|refresh[_-]?token|authorization|password|client_secret|private_key|credentials?)$",
    re.I,
)
_SECRET_TEXT = re.compile(
    r"\bsk-[A-Za-z0-9_-]{12,}|"
    r"(?i:api[_-]?key|access[_-]?token|authorization|password)\s*[=:]\s*[\"']?[^\s\"',;}]+"
)
_BEARER = re.compile(r"\bBearer\s+[^\s\"',;]+", re.I)


def _clean(value: object) -> object:
    """Redact credentials that may occur in tool arguments or error details."""
    if is_dataclass(value) and not isinstance(value, type):
        return _clean(asdict(value))
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]" if _SECRET_KEYS.search(str(key)) else _clean(item) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_clean(item) for item in value]
    if isinstance(value, str):
        return _SECRET_TEXT.sub("[REDACTED]", _BEARER.sub("[REDACTED]", value))
    return value


def _record(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", _clean(value))


def _trace_record(trace: AgentTrace) -> dict[str, Any]:
    row = _record(trace)
    if trace.messages_json:
        try:
            row["messages_json"] = _clean(json.loads(trace.messages_json))
        except ValueError:
            row["messages_json"] = _clean(trace.messages_json)
    return row


def _visible_events(
    events: Sequence[GameEvent], seats: Sequence[Seat], view: ReplayView, seat_id: SeatId | None
) -> list[GameEvent]:
    if view == "public":
        players = [seat.id for seat in seats if seat.role == "player"]
        return [
            event
            for event in events
            if players
            and event.visibility.kind in ("scene", "ooc")
            and all(event.visibility.visible_to(player) for player in players)
        ]
    return [event for event in events if event.visibility.visible_to(seat_id)]


class ReplayService(BaseService):
    """Local owner entry point for exporting recorded play."""

    clock: Clock
    games: SqlGameRepository
    seats: SqlSeatRepository
    game_events: SqlGameEventRepository
    game_state: SqlGameStateRepository
    game_knowledge: SqlKnowledgeRepository
    rule_snapshots: SqlRuleRepository
    agent_traces: SqlAgentTraceRepository
    module_service: ModuleService

    async def export(
        self, game_id: GameId, *, view: ReplayView = "owner", seat_id: SeatId | None = None
    ) -> dict[str, Any]:
        if view not in ("owner", "public", "seat") or (view == "seat") != (seat_id is not None):
            raise ValidationError("Choose owner, public, or seat with a seat ID.")
        game = await self.games.get(game_id)
        if game is None:
            raise NotFound("game", game_id)
        seats = tuple(await self.seats.for_game(game_id))
        viewer = next((seat for seat in seats if seat.id == seat_id), None)
        if view == "seat" and viewer is None:
            raise NotFound("seat", seat_id)
        # Seat exports use the audience recorded on each event.
        all_events = tuple(await self.game_events.visible(game_id, None))
        events = _visible_events(all_events, seats, view, seat_id)
        seen = {event.author_seat_id for event in events}
        known_seats = (
            seats
            if view == "owner"
            else tuple(seat for seat in seats if seat.id == seat_id or seat.id in seen or seat.role == "gm")
        )
        traces = tuple(await self.agent_traces.for_game(game_id))
        visible_traces = (
            traces
            if view == "owner"
            else tuple(trace for trace in traces if view == "seat" and trace.seat_id == seat_id and trace.role != "gm")
        )
        state = tuple(await self.game_state.for_game(game_id))
        # Rebuild shared state from changes that this reader witnessed.
        shared_state: dict[str, object] = {}
        for event in events:
            change = event.detail.state
            if change is not None and change.seat_id is None:
                shared_state[change.key] = _record(change)
        state_rows = (
            [_record(item) for item in state]
            if view == "owner"
            else [
                *[_record(item) for item in state if view == "seat" and item.seat_id == seat_id],
                *shared_state.values(),
            ]
        )
        knowledge: list[dict[str, Any]] = []
        for seat in seats if view == "owner" else (() if viewer is None else (viewer,)):
            knowledge.extend(_record(entry) for entry in await self.game_knowledge.for_seat(seat.id))
        version = await self.module_service.version(game.module_version_id)
        snapshot = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        trace_rows = [_trace_record(trace) for trace in visible_traces]
        data: dict[str, Any] = {
            "format": "fireside.replay",
            "version": "2.0",
            "exported_at": self.clock.now().isoformat(),
            "view": {"kind": view, "seat_id": seat_id},
            "game": {
                "id": game.id,
                "title": game.title,
                "rules": game.rules,
                "status": game.status,
                "created_at": game.created_at.isoformat(),
                "updated_at": game.updated_at.isoformat(),
            },
            "module": {
                "id": version.module_id,
                "version_id": version.id,
                "number": version.number,
                "title": version.content.title,
                "fingerprint": version.fingerprint,
            },
            "rule_snapshot": None
            if snapshot is None
            else {
                "id": snapshot.id,
                "title": snapshot.title,
                "fingerprint": snapshot.fingerprint,
                "documents": len(snapshot.documents),
            },
            "seats": [
                _record(seat) if view == "owner" else {"id": seat.id, "name": seat.name, "role": seat.role}
                for seat in known_seats
            ],
            "events": [_record(event) for event in events],
            "state": state_rows,
            "knowledge": knowledge,
            "traces": trace_rows,
            "usage": {
                "scope": "all_game_calls" if view == "owner" else "visible_calls",
                "trace_count": len(visible_traces),
                "requests": sum(trace.requests for trace in visible_traces),
                "tokens_in": sum(trace.tokens_in for trace in visible_traces),
                "tokens_out": sum(trace.tokens_out for trace in visible_traces),
                "cost_usd_micros": sum(trace.cost_usd_micros for trace in visible_traces),
                "cost_unknown": any(trace.cost_unknown for trace in visible_traces),
            },
            "completion": {
                "ended": game.status == "ended",
                "system_messages": [event.text for event in events if event.kind == "system"],
                "last_visible_seq": events[-1].seq if events else 0,
            },
        }
        if view == "owner":
            data["runtime"] = _record(game)
            data["seat_views"] = {
                str(seat.id): {
                    "name": seat.name,
                    "event_seqs": [e.seq for e in all_events if e.visibility.visible_to(seat.id)],
                }
                for seat in seats
            }
        return _record(data)

    @staticmethod
    def markdown(replay: dict[str, Any]) -> str:
        lines = [f"# {replay['game']['title']}", "", f"View: {replay['view']['kind']}", ""]
        names = {s["id"]: s["name"] for s in replay["seats"]}
        for event in replay["events"]:
            author = event["detail"].get("voice") or names.get(event["author_seat_id"], "Table")
            lines.extend([f"## {event['seq']} · {event['kind']} · {author}", "", event["text"], ""])
            if roll := event["detail"].get("roll"):
                lines.extend([f"Dice {roll['dice']} · {roll['formula']} = {roll['value']}", ""])
        for key in ("state", "usage", "completion", "rule_snapshot"):
            lines.extend([f"## {key}", "", "```json", json.dumps(replay[key], ensure_ascii=False, indent=2), "```", ""])
        return "\n".join(lines)
