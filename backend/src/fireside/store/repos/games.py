"""Game, event and seat repositories."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime

from fireside_kernel.errors import ValidationError
from fireside_kernel.paging import Page, decode_cursor, paginate
from sqlalchemy import ColumnElement, delete, func, insert, select, tuple_, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside.models.agents import ConversationWindow
from fireside.models.ids import GameEventId, GameId, ModuleId, PrincipalId, SeatId
from fireside.models.play import (
    EventKind,
    Game,
    GameEvent,
    GameReadingCursor,
    GameStatus,
    Seat,
    SeatTurnCursor,
    StateItem,
)
from fireside.store.entities.games import (
    GameEntity,
    GameEventEntity,
    GameReadingCursorEntity,
    GameStateEntity,
    SeatAgentInstructionsEntity,
    SeatAgentMessageEntity,
    SeatAgentSessionEntity,
    SeatEntity,
)
from fireside.store.orm.repository import BaseEntityRepository
from fireside.store.orm.session import add_post_commit_hook
from fireside.store.session_messages import StoredMessage, decode_messages, encode_messages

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
        """Store what play changes; the module version, rules and GM persona are written once, when the game opens."""
        await self._execute(
            update(GameEntity)
            .where(GameEntity.id == game.id)
            .values(
                title=game.title,
                status=game.status,
                pace=game.pace,
                scene=game.scene,
                director_brief=game.director_brief,
                channel=game.channel,
                floor_queue=game.floor_queue,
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
        where: Callable[[GameEvent], bool] | None = None,
    ) -> Sequence[GameEvent]:
        """Events the viewer may see, oldest first; `limit` keeps the latest matches."""
        e = GameEventEntity
        conds: list[ColumnElement[bool]] = [e.game_id == game_id, e.seq > after_seq]
        if before_seq is not None:
            conds.append(e.seq < before_seq)
        if kinds is not None:
            conds.append(e.kind.in_(list(kinds)))
        rows = await self._execute(select(e).where(*conds).order_by(e.seq))
        visible = [
            event
            for row in rows.scalars()
            if (event := row.to_domain()).visibility.visible_to(seat_id) and (where is None or where(event))
        ]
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


class GameStateRepository(BaseEntityRepository[GameStateEntity]):
    """The game runtime overlay keyed by (game, document, attribute); an empty doc_key holds legacy shared state."""

    async def for_game(self, game_id: GameId) -> Sequence[StateItem]:
        rows = await self._execute(
            select(GameStateEntity)
            .where(GameStateEntity.game_id == game_id)
            .order_by(GameStateEntity.doc_key, GameStateEntity.key)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def get(self, game_id: GameId, doc_key: str, key: str) -> StateItem | None:
        s = GameStateEntity
        row = (
            await self._execute(
                select(s)
                .where(s.game_id == game_id, s.doc_key == doc_key, s.key == key)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def put(self, item: StateItem) -> None:
        values = self._columns(
            GameStateEntity,
            game_id=item.game_id,
            doc_key=item.doc_key,
            key=item.key,
            value=item.value,
            updated_at=item.updated_at,
        )
        stmt = sqlite_insert(GameStateEntity).values(values)
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["game_id", "doc_key", "key"],
                set_={"value": stmt.excluded.value, "updated_at": stmt.excluded.updated_at},
            )
        )

    async def delete(self, game_id: GameId, doc_key: str, key: str) -> None:
        s = GameStateEntity
        await self._execute(delete(s).where(s.game_id == game_id, s.doc_key == doc_key, s.key == key))


class SeatTurnCursorRepository(BaseEntityRepository[SeatAgentSessionEntity]):
    async def get(self, seat_id: SeatId) -> SeatTurnCursor | None:
        session = SeatAgentSessionEntity
        row = (
            await self._execute(
                select(session.last_synced_seq, session.input_seq, session.brief_seq).where(session.seat_id == seat_id)
            )
        ).one_or_none()
        if row is None:
            return None
        return SeatTurnCursor(seat_id=seat_id, last_synced_seq=row[0], input_seq=row[1], brief_seq=row[2])

    async def put(self, cursor: SeatTurnCursor) -> None:
        # The existing metadata row requires a model ID. An external worker can advance the event stream
        # without a local conversation window, for which the stored model ID is empty.
        values = cursor.model_dump(exclude={"seat_id"})
        stmt = sqlite_insert(SeatAgentSessionEntity).values(seat_id=cursor.seat_id, model_id="", **values)
        await self._execute(stmt.on_conflict_do_update(index_elements=["seat_id"], set_=values))


class ConversationWindowRepository(BaseEntityRepository[SeatAgentSessionEntity]):
    def after_commit(self, hook: Callable[[], Awaitable[None]]) -> None:
        add_post_commit_hook(hook)

    async def _messages(self, seat_id: SeatId) -> list[StoredMessage]:
        message = SeatAgentMessageEntity
        rows = await self._execute(
            select(message.message_json, message.instructions_key)
            .where(message.seat_id == seat_id)
            .order_by(message.position)
        )
        return [StoredMessage(content, key) for content, key in rows]

    async def get(self, seat_id: SeatId) -> ConversationWindow | None:
        # One SELECT gives readers a consistent window even if a compaction commits while it is loaded.
        # Separate reads of metadata, instructions and messages could combine different committed windows.
        message = SeatAgentMessageEntity
        instruction = SeatAgentInstructionsEntity
        rows = (
            await self._execute(
                select(
                    SeatAgentSessionEntity.model_id, message.message_json, message.instructions_key, instruction.content
                )
                .outerjoin(message, message.seat_id == SeatAgentSessionEntity.seat_id)
                .outerjoin(
                    instruction,
                    (instruction.seat_id == message.seat_id) & (instruction.key == message.instructions_key),
                )
                .where(SeatAgentSessionEntity.seat_id == seat_id)
                .order_by(message.position)
            )
        ).all()
        if not rows or not rows[0][0]:
            return None
        instructions = {key: content for _, _, key, content in rows if key is not None and content is not None}
        messages = [StoredMessage(content, key) for _, content, key, _ in rows if content is not None]
        return ConversationWindow(model_id=rows[0][0], messages_json=decode_messages(messages, instructions))

    async def put(self, seat_id: SeatId, window: ConversationWindow) -> None:
        """Keep the common prefix in place and replace only the changed suffix, in the caller's write.

        Publishing normally appends messages. A history rewrite replaces the changed suffix and removes unused
        instructions in the same transaction.
        """
        messages, instructions = encode_messages(window.messages_json)
        current = await self._messages(seat_id)
        prefix = 0
        for old, new in zip(current, messages, strict=False):
            if old != new:
                break
            prefix += 1
        instruction = SeatAgentInstructionsEntity
        known = set((await self._execute(select(instruction.key).where(instruction.seat_id == seat_id))).scalars())
        stmt = sqlite_insert(SeatAgentSessionEntity).values(
            seat_id=seat_id, model_id=window.model_id, last_synced_seq=0
        )
        await self._execute(stmt.on_conflict_do_update(index_elements=["seat_id"], set_={"model_id": window.model_id}))
        if new_instructions := [
            {"seat_id": seat_id, "key": key, "content": content}
            for key, content in instructions.items()
            if key not in known
        ]:
            await self._execute(insert(instruction), new_instructions)
        message = SeatAgentMessageEntity
        if prefix < len(current):
            await self._execute(delete(message).where(message.seat_id == seat_id, message.position >= prefix))
        if appended := [
            {
                "seat_id": seat_id,
                "position": position,
                "message_json": stored.message_json,
                "instructions_key": stored.instructions_key,
            }
            for position, stored in enumerate(messages[prefix:], start=prefix)
        ]:
            await self._execute(insert(message), appended)
        if unused := known - instructions.keys():
            await self._execute(delete(instruction).where(instruction.seat_id == seat_id, instruction.key.in_(unused)))
