"""Map committed domain events to authorized WebSocket frames."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fireside_kernel.events import DomainEvent

from fireside.server.broadcaster import EVERYONE, OWNER_ONLY, SIGNAL, Broadcaster, FrameSpec, Topic, Visibility
from fireside.server.dto import j
from fireside.store.repositories import SqlRepositories
from fireside_models import events as ev
from fireside_models.ids import GameId, WorldId

logger = logging.getLogger(__name__)

_Handler = Callable[[Any], Awaitable[list[FrameSpec]]]


def envelope(topic: Topic, payload: object) -> dict[str, Any]:
    key = "game_id" if topic[0] == "game" else "world_id"
    return {"ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"), key: topic[1], "payload": payload}


def game_topic(game_id: GameId) -> Topic:
    return ("game", game_id)


def _world(world_id: WorldId) -> Topic:
    return ("world", world_id)


class FrameMapper:
    """Look up committed event data and build frames for the relevant topics."""

    def __init__(self, repos: SqlRepositories, broadcaster: Broadcaster) -> None:
        self.repos, self.broadcaster = repos, broadcaster
        self._handlers: dict[type[DomainEvent], _Handler] = {
            ev.GameEventAppended: self._game_event,
            ev.GameUpdated: self._game_updated,
            ev.SeatChanged: self._seat_changed,
            ev.KnowledgeChanged: self._knowledge_changed,
            ev.UsageRecorded: self._usage_recorded,
            ev.MediaAssetCreated: self._media_asset_changed,
            ev.MediaAssetUpdated: self._media_asset_changed,
            ev.MediaAssetArchived: self._media_asset_changed,
        }

    async def map(self, e: DomainEvent) -> list[FrameSpec]:
        handler = self._handlers.get(type(e))
        return await handler(e) if handler is not None else []

    async def _game_event(self, e: ev.GameEventAppended) -> list[FrameSpec]:
        event = await self.repos.game_events.get(e.game_event_id)
        if event is None:
            return []
        t = game_topic(e.game_id)
        return [FrameSpec(t, e.name, envelope(t, j(event)), Visibility("event", event=event.visibility))]

    async def _game_updated(self, e: ev.GameUpdated) -> list[FrameSpec]:
        t = game_topic(e.game_id)
        return [FrameSpec(t, e.name, envelope(t, {}), EVERYONE)]

    async def _seat_changed(self, e: ev.SeatChanged) -> list[FrameSpec]:
        t = game_topic(e.game_id)
        seats = await self.repos.seats.for_game(e.game_id)
        self.broadcaster.reseat(t, {s.occupant.principal_id: s.id for s in seats if s.occupant.principal_id})
        return [FrameSpec(t, e.name, envelope(t, {}), SIGNAL)]

    async def _knowledge_changed(self, e: ev.KnowledgeChanged) -> list[FrameSpec]:
        t = game_topic(e.game_id)
        gm = next((seat.id for seat in await self.repos.seats.for_game(e.game_id) if seat.role == "gm"), None)
        seats = frozenset(seat for seat in (e.seat_id, gm) if seat is not None)
        return [FrameSpec(t, e.name, envelope(t, {"seat_id": e.seat_id}), Visibility("seats", seats=seats))]

    async def _usage_recorded(self, e: ev.UsageRecorded) -> list[FrameSpec]:
        if e.game_id is None:
            return []
        t = game_topic(e.game_id)
        payload = {"cost_usd_micros": e.cost_usd_micros}
        self.broadcaster.emit(t, e.name, envelope(t, payload), OWNER_ONLY, coalesce=True)
        return []

    async def _media_asset_changed(
        self, e: ev.MediaAssetCreated | ev.MediaAssetUpdated | ev.MediaAssetArchived
    ) -> list[FrameSpec]:
        if e.world_id is None:
            return []
        t = _world(e.world_id)
        return [FrameSpec(t, e.name, envelope(t, {"asset_id": e.asset_id}), OWNER_ONLY)]


__all__ = ["FrameMapper", "envelope", "game_topic"]
