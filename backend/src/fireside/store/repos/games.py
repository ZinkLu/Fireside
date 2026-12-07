"""Game, event and seat repositories."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from fireside_kernel.errors import ValidationError
from fireside_kernel.paging import Page, decode_cursor, paginate
from sqlalchemy import ColumnElement, delete, func, select, tuple_, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside.models.ids import GameEventId, GameId, KnowledgeId, ModuleId, PrincipalId, SeatId
from fireside.models.play import (
    EventKind,
    Game,
    GameEvent,
    GameReadingCursor,
    GameStatus,
    KnowledgeEntry,
    Seat,
    SeatAgentSession,
    StateItem,
)
from fireside.store.entities.games import (
    GameEntity,
    GameEventEntity,
    GameKnowledgeEntity,
    GameReadingCursorEntity,
    GameStateEntity,
    SeatAgentSessionEntity,
    SeatEntity,
)
from fireside.store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


def _recent_key(game: Game) -> str:
    """Keep the sort boundary usable after its game is updated or deleted."""
    return f"{game.id}|{game.updated_at.isoformat()}"


class GameRepository(BaseEntityRepository[GameEntity]):
    async def get(self, game_id: GameId) -> Game | None:
        row = (
            await self._execute(
                select(GameEntity).where(GameEntity.id == game_id).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def add(self, game: Game) -> None:
        await self._add_entity(GameEntity.from_domain(game))

    async def save(self, game: Game) -> None:
        await self._execute(
            update(GameEntity)
            .where(GameEntity.id == game.id)
            .values(
                title=game.title,
                status=game.status,
                pace=game.pace,
                scene=game.scene,
                plan=game.plan,
                pending_roll=game.pending_roll,
                pending_speakers=game.pending_speakers,
                updated_at=game.updated_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def list(
        self,
        *,
        cursor: str | None = None,
        limit: int = 20,
        exclude_game_id: GameId | None = None,
        status: GameStatus | None = None,
    ) -> Page[Game]:
        query = select(GameEntity).order_by(GameEntity.updated_at.desc(), GameEntity.id.desc())
        if exclude_game_id is not None:
            query = query.where(GameEntity.id != exclude_game_id)
        if status is not None:
            query = query.where(GameEntity.status == status)
        if after := decode_cursor(cursor, "gam"):
            try:
                last_id, timestamp = after.split("|", 1)
                updated_at = datetime.fromisoformat(timestamp)
                if updated_at.tzinfo is None:
                    raise ValueError("Cursor timestamp must include a timezone")
                updated_at = updated_at.astimezone(UTC)
            except (ValueError, OverflowError) as exc:
                raise ValidationError("Invalid game cursor") from exc
            query = query.where(tuple_(GameEntity.updated_at, GameEntity.id) < (updated_at, last_id))
        rows = await self._execute(query.limit(limit + 1).execution_options(populate_existing=True))
        return paginate(
            [row.to_domain() for row in rows.scalars()],
            limit,
            _recent_key,
        )

    async def count_active(self) -> int:
        return (
            await self._execute(select(func.count()).select_from(GameEntity).where(GameEntity.status == "active"))
        ).scalar_one()

    async def delete(self, game_id: GameId) -> None:
        await self._execute(delete(GameEntity).where(GameEntity.id == game_id))

    async def for_module(self, module_id: ModuleId) -> Sequence[Game]:
        rows = await self._execute(select(GameEntity).where(GameEntity.module_id == module_id))
        return tuple(row.to_domain() for row in rows.scalars())

    async def by_client_key(self, client_key: str) -> Game | None:
        row = (
            await self._execute(
                select(GameEntity).where(GameEntity.client_key == client_key).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None


class SeatRepository(BaseEntityRepository[SeatEntity]):
    async def get(self, seat_id: SeatId) -> Seat | None:
        row = (
            await self._execute(
                select(SeatEntity).where(SeatEntity.id == seat_id).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def add(self, seat: Seat) -> None:
        await self._add_entity(SeatEntity.from_domain(seat))

    async def save(self, seat: Seat) -> None:
        await self._execute(
            update(SeatEntity)
            .where(SeatEntity.id == seat.id)
            .values(
                occupant_kind=seat.occupant.kind,
                occupant_principal_id=seat.occupant.principal_id,
                occupant_name=seat.occupant.display_name,
                on_scene=seat.on_scene,
                model_id=seat.model_id,
                note=seat.note,
                updated_at=seat.updated_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def for_game(self, game_id: GameId) -> Sequence[Seat]:
        rows = await self._execute(
            select(SeatEntity)
            .where(SeatEntity.game_id == game_id)
            .order_by(SeatEntity.sort_order, SeatEntity.id)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def for_principal(self, principal_id: PrincipalId) -> Sequence[Seat]:
        rows = await self._execute(
            select(SeatEntity)
            .where(SeatEntity.occupant_principal_id == principal_id)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())


class GameEventRepository(BaseEntityRepository[GameEventEntity]):
    async def add(self, event: GameEvent) -> None:
        await self._add_entity(GameEventEntity.from_domain(event))

    async def get(self, event_id: GameEventId) -> GameEvent | None:
        entity = await self._get_entity(event_id)
        return entity.to_domain() if entity else None

    async def by_client_key(self, game_id: GameId, client_key: str) -> GameEvent | None:
        row = (
            await self._execute(
                select(GameEventEntity).where(
                    GameEventEntity.game_id == game_id, GameEventEntity.client_key == client_key
                )
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def last_seq(self, game_id: GameId) -> int:
        value = (
            await self._execute(select(func.max(GameEventEntity.seq)).where(GameEventEntity.game_id == game_id))
        ).scalar_one_or_none()
        return value or 0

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
        e = GameEventEntity
        conds: list[ColumnElement[bool]] = [e.game_id == game_id, e.seq > after_seq]
        if before_seq is not None:
            conds.append(e.seq < before_seq)
        if kinds is not None:
            conds.append(e.kind.in_(list(kinds)))
        rows = await self._execute(select(e).where(*conds).order_by(e.seq))
        visible = [event for row in rows.scalars() if (event := row.to_domain()).visibility.visible_to(seat_id)]
        return visible if limit is None else visible[-limit:]


class GameReadingCursorRepository(BaseEntityRepository[GameReadingCursorEntity]):
    async def get(self, game_id: GameId, principal_id: PrincipalId) -> GameReadingCursor | None:
        row = (
            await self._execute(
                select(GameReadingCursorEntity)
                .where(
                    GameReadingCursorEntity.game_id == game_id,
                    GameReadingCursorEntity.principal_id == principal_id,
                )
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def advance(
        self, game_id: GameId, principal_id: PrincipalId, last_read_seq: int, updated_at: datetime
    ) -> GameReadingCursor:
        """Move one principal's cursor forward without allowing a stale writer to move it back."""
        stmt = sqlite_insert(GameReadingCursorEntity).values(
            game_id=game_id,
            principal_id=principal_id,
            last_read_seq=last_read_seq,
            updated_at=updated_at,
        )
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["game_id", "principal_id"],
                set_={
                    "last_read_seq": func.max(GameReadingCursorEntity.last_read_seq, stmt.excluded.last_read_seq),
                    "updated_at": stmt.excluded.updated_at,
                },
            )
        )
        cursor = await self.get(game_id, principal_id)
        if cursor is None:  # pragma: no cover - the upsert above created the row.
            raise RuntimeError("Reading cursor upsert did not persist")
        return cursor


class KnowledgeRepository(BaseEntityRepository[GameKnowledgeEntity]):
    async def get(self, entry_id: KnowledgeId) -> KnowledgeEntry | None:
        row = (
            await self._execute(
                select(GameKnowledgeEntity)
                .where(GameKnowledgeEntity.id == entry_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def add(self, entry: KnowledgeEntry) -> None:
        await self._add_entity(GameKnowledgeEntity.from_domain(entry))

    async def for_seat(self, seat_id: SeatId) -> Sequence[KnowledgeEntry]:
        rows = await self._execute(
            select(GameKnowledgeEntity)
            .where(GameKnowledgeEntity.seat_id == seat_id)
            .order_by(GameKnowledgeEntity.created_at, GameKnowledgeEntity.id)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def by_client_key(self, game_id: GameId, client_key: str) -> KnowledgeEntry | None:
        row = (
            await self._execute(
                select(GameKnowledgeEntity)
                .where(GameKnowledgeEntity.game_id == game_id, GameKnowledgeEntity.client_key == client_key)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None


class GameStateRepository(BaseEntityRepository[GameStateEntity]):
    async def for_game(self, game_id: GameId) -> Sequence[StateItem]:
        rows = await self._execute(
            select(GameStateEntity)
            .where(GameStateEntity.game_id == game_id)
            .order_by(GameStateEntity.seat_key, GameStateEntity.key)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def get(self, game_id: GameId, seat_id: SeatId | None, key: str) -> StateItem | None:
        s = GameStateEntity
        row = (
            await self._execute(
                select(s)
                .where(s.game_id == game_id, s.seat_key == (seat_id or ""), s.key == key)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def put(self, item: StateItem) -> None:
        values = self._columns(
            GameStateEntity,
            game_id=item.game_id,
            seat_key=item.seat_id or "",
            key=item.key,
            value=item.value,
            updated_at=item.updated_at,
        )
        stmt = sqlite_insert(GameStateEntity).values(values)
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["game_id", "seat_key", "key"],
                set_={"value": stmt.excluded.value, "updated_at": stmt.excluded.updated_at},
            )
        )

    async def delete(self, game_id: GameId, seat_id: SeatId | None, key: str) -> None:
        s = GameStateEntity
        await self._execute(delete(s).where(s.game_id == game_id, s.seat_key == (seat_id or ""), s.key == key))


class SeatAgentSessionRepository(BaseEntityRepository[SeatAgentSessionEntity]):
    async def get(self, seat_id: SeatId) -> SeatAgentSession | None:
        row = (
            await self._execute(
                select(SeatAgentSessionEntity)
                .where(SeatAgentSessionEntity.seat_id == seat_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def put(self, session: SeatAgentSession) -> None:
        stmt = sqlite_insert(SeatAgentSessionEntity).values(
            seat_id=session.seat_id,
            model_id=session.model_id,
            last_synced_seq=session.last_synced_seq,
            messages_json=session.messages_json,
        )
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["seat_id"],
                set_={
                    "model_id": stmt.excluded.model_id,
                    "last_synced_seq": stmt.excluded.last_synced_seq,
                    "messages_json": stmt.excluded.messages_json,
                },
            )
        )
