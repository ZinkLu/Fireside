"""Repository interfaces for play services."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from fireside_kernel.ids import GameEventId, GameId, KnowledgeId, ModuleId, PrincipalId, SeatId
from fireside_kernel.paging import Page
from fireside_kernel.repositories import Repositories
from fireside_world.domain.rules import RuleSnapshotRepository

from fireside_play.domain.model import (
    EventKind,
    Game,
    GameEvent,
    GameStatus,
    KnowledgeEntry,
    Seat,
    SeatAgentSession,
    StateItem,
)


class GameRepository(Protocol):
    async def get(self, game_id: GameId) -> Game | None: ...
    async def add(self, game: Game) -> None: ...
    async def save(self, game: Game) -> None: ...
    async def list(
        self,
        *,
        cursor: str | None = None,
        limit: int = 20,
        exclude_game_id: GameId | None = None,
        status: GameStatus | None = None,
    ) -> Page[Game]: ...
    async def count_active(self) -> int: ...
    async def delete(self, game_id: GameId) -> None: ...
    async def for_module(self, module_id: ModuleId) -> Sequence[Game]: ...
    async def by_client_key(self, client_key: str) -> Game | None: ...


class SeatRepository(Protocol):
    async def get(self, seat_id: SeatId) -> Seat | None: ...
    async def add(self, seat: Seat) -> None: ...
    async def save(self, seat: Seat) -> None: ...
    async def for_game(self, game_id: GameId) -> Sequence[Seat]: ...
    async def for_principal(self, principal_id: PrincipalId) -> Sequence[Seat]: ...


class GameEventRepository(Protocol):
    async def add(self, event: GameEvent) -> None: ...
    async def get(self, event_id: GameEventId) -> GameEvent | None: ...
    async def by_client_key(self, game_id: GameId, client_key: str) -> GameEvent | None: ...
    async def last_seq(self, game_id: GameId) -> int: ...
    async def visible(
        self,
        game_id: GameId,
        seat_id: SeatId | None,
        *,
        after_seq: int = 0,
        before_seq: int | None = None,
        limit: int | None = None,
        kinds: Sequence[EventKind] | None = None,
    ) -> Sequence[GameEvent]:
        """Return events visible to the seat in ascending sequence order. An observing owner passes None."""
        ...


class KnowledgeRepository(Protocol):
    async def get(self, entry_id: KnowledgeId) -> KnowledgeEntry | None: ...
    async def add(self, entry: KnowledgeEntry) -> None: ...
    async def for_seat(self, seat_id: SeatId) -> Sequence[KnowledgeEntry]: ...
    async def by_client_key(self, game_id: GameId, client_key: str) -> KnowledgeEntry | None: ...


class GameStateRepository(Protocol):
    async def for_game(self, game_id: GameId) -> Sequence[StateItem]: ...
    async def get(self, game_id: GameId, seat_id: SeatId | None, key: str) -> StateItem | None: ...
    async def put(self, item: StateItem) -> None: ...
    async def delete(self, game_id: GameId, seat_id: SeatId | None, key: str) -> None: ...


class SeatAgentSessionRepository(Protocol):
    async def get(self, seat_id: SeatId) -> SeatAgentSession | None: ...
    async def put(self, memory: SeatAgentSession) -> None: ...


class PlayRepos(Repositories, Protocol):
    """Repository interfaces used by the table."""

    @property
    def games(self) -> GameRepository: ...
    @property
    def seats(self) -> SeatRepository: ...
    @property
    def game_events(self) -> GameEventRepository: ...
    @property
    def game_knowledge(self) -> KnowledgeRepository: ...
    @property
    def game_state(self) -> GameStateRepository: ...
    @property
    def seat_agent_sessions(self) -> SeatAgentSessionRepository: ...
    @property
    def rule_snapshots(self) -> RuleSnapshotRepository: ...


__all__ = [
    "GameEventRepository",
    "GameRepository",
    "GameStateRepository",
    "KnowledgeRepository",
    "PlayRepos",
    "RuleSnapshotRepository",
    "SeatAgentSessionRepository",
    "SeatRepository",
]
