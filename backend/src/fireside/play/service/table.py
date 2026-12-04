"""Domain actions shared by human controllers and agent tools."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, overload

from fireside_dice import Dice
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.events import EventCollector
from pydantic import JsonValue, TypeAdapter

from fireside.models.events import GameEventAppended, GameUpdated, KnowledgeChanged, SeatChanged
from fireside.models.ids import EntityId, GameId, SeatId, new_game_event_id, new_knowledge_id
from fireside.models.play import (
    CalcResult,
    EventDetail,
    EventKind,
    EventVisibility,
    Game,
    GameEvent,
    GamePace,
    KnowledgeEntry,
    Occupant,
    PendingRoll,
    RollComparator,
    Scene,
    Seat,
    StateChange,
    StateItem,
)
from fireside.play.calculator import run_calculation
from fireside.play.dice import parse_formula, roll_check
from fireside.play.service.games import gm_seat
from fireside.store.repos.games import (
    GameEventRepository,
    GameRepository,
    GameStateRepository,
    KnowledgeRepository,
    SeatRepository,
)

if TYPE_CHECKING:
    from fireside.play.service.games import GameService


@overload
def user_key(owner: str, client_key: str, operation: str) -> str: ...
@overload
def user_key(owner: str, client_key: None, operation: str) -> None: ...
def user_key(owner: str, client_key: str | None, operation: str) -> str | None:
    return f"u:{owner}:{operation}:{client_key}" if client_key else None


def _text(value: str, limit: int = 32000) -> str:
    value = value.strip()
    if not value or len(value) > limit:
        raise ValidationError(f"Supply text between 1 and {limit} characters.")
    return value


class _Unset:
    pass


_UNSET = _Unset()


class TableService(BaseService):
    clock: Clock
    collector: EventCollector
    games: GameRepository
    seats: SeatRepository
    game_events: GameEventRepository
    game_knowledge: KnowledgeRepository
    game_state: GameStateRepository
    dice: Dice
    game_service: GameService

    async def _character_doc(self, game: Game, name: str) -> EntityId | None:
        """Resolve a speaker or roll actor name case-insensitively against frozen character names and aliases."""
        query = name.strip().casefold()
        if not query:
            return None
        content = (await self.game_service.version(game)).content
        characters = [entity for entity in content.entities if entity.doc_type == "character"]
        exact = [entity.id for entity in characters if entity.name.casefold() == query]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            return None
        aliased = [entity.id for entity in characters if any(alias.casefold() == query for alias in entity.aliases)]
        return aliased[0] if len(aliased) == 1 else None

    async def _active(self, game_id: GameId) -> Game:
        game = await self.game_service.game(game_id)
        if game.status != "active":
            raise PreconditionFailed(ErrorCode.E_GAME_NOT_ACTIVE, "The game has ended.")
        return game

    async def _save(self, game: Game) -> Game:
        game = game.model_copy(update={"updated_at": self.clock.now()})
        await self.games.save(game)
        self.collector.collect(GameUpdated(game_id=game.id))
        return game

    async def scene_visibility(self, game: Game) -> EventVisibility:
        """Address the GM and every seat present in the shared scene."""
        seats = await self.seats.for_game(game.id)
        return EventVisibility(kind="scene", seat_ids=tuple(s.id for s in seats if s.role == "gm" or s.on_scene))

    async def _private(self, game: Game, *ids: SeatId) -> EventVisibility:
        gm = gm_seat(await self.seats.for_game(game.id))
        return EventVisibility(kind="seats" if ids else "gm_only", seat_ids=tuple(dict.fromkeys((gm.id, *ids))))

    async def _append(
        self,
        game: Game,
        kind: EventKind,
        text: str,
        vis: EventVisibility,
        *,
        author: SeatId | None = None,
        detail: EventDetail = EventDetail(),
        key: str | None = None,
    ) -> GameEvent:
        if key and (hit := await self.game_events.by_client_key(game.id, key)):
            return hit
        event = GameEvent(
            id=new_game_event_id(),
            game_id=game.id,
            seq=await self.game_events.last_seq(game.id) + 1,
            kind=kind,
            text=text,
            visibility=vis,
            author_seat_id=author,
            detail=detail,
            client_key=key,
            created_at=self.clock.now(),
        )
        await self.game_events.add(event)
        self.collector.collect(GameEventAppended(game_id=game.id, game_event_id=event.id, seq=event.seq))
        return event

    async def post(
        self, game_id: GameId, seat_id: SeatId, *, speech: str = "", action: str = "", client_key: str | None = None
    ) -> tuple[GameEvent, ...]:
        game = await self._active(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        if client_key and (done := await self.game_events.by_client_key(game_id, client_key)):
            return (done,)
        if (
            not seat.on_scene
            or game.pace == "paused"
            or game.pace == "turns"
            and game.pending_speakers[:1] != (seat_id,)
        ):
            raise ValidationError("This seat cannot act in the current scene or pace.")
        pairs: list[tuple[EventKind, str]] = [("speech", speech), ("action", action)]
        vis = await self.scene_visibility(game)
        events = []
        for kind, text in pairs:
            if text.strip():
                events.append(
                    await self._append(
                        game,
                        kind,
                        _text(text),
                        vis,
                        author=seat_id,
                        detail=EventDetail(doc=seat.entity_id),
                        key=client_key if not events else None,
                    )
                )
        if not events:
            raise ValidationError("Supply speech or an action.")
        await self._save(
            game.model_copy(update={"pending_speakers": tuple(i for i in game.pending_speakers if i != seat_id)})
        )
        return tuple(events)

    async def table_talk(
        self, game_id: GameId, text: str, *, sender: SeatId | None = None, client_key: str | None = None
    ) -> GameEvent:
        game = await self.game_service.game(game_id)
        return await self._append(game, "ooc", _text(text), EventVisibility(kind="ooc"), author=sender, key=client_key)

    async def narrate(self, game_id: GameId, text: str, *, client_key: str | None = None) -> GameEvent:
        game = await self._active(game_id)
        gm = gm_seat(await self.seats.for_game(game.id))
        return await self._append(
            game, "narration", _text(text), await self.scene_visibility(game), author=gm.id, key=client_key
        )

    async def speak_as(
        self, game_id: GameId, name: str, *, speech: str = "", action: str = "", client_key: str | None = None
    ) -> tuple[GameEvent, ...]:
        game = await self._active(game_id)
        seats = await self.seats.for_game(game_id)
        name = _text(name, 100)
        if any(name.casefold() in {n.casefold() for n in (s.name, *s.aliases)} for s in seats):
            raise ValidationError("A seated character controls their own speech and actions.")
        if not speech.strip() and not action.strip():
            raise ValidationError("Supply speech or action.")
        vis = await self.scene_visibility(game)
        doc = await self._character_doc(game, name)
        out = []
        pairs: list[tuple[EventKind, str]] = [("speech", speech), ("action", action)]
        for kind, body in pairs:
            if body.strip():
                out.append(
                    await self._append(
                        game,
                        kind,
                        _text(body),
                        vis,
                        author=gm_seat(seats).id,
                        detail=EventDetail(voice=name, doc=doc),
                        key=f"{client_key}:{kind}" if client_key else None,
                    )
                )
        return tuple(out)

    async def set_scene(
        self,
        game_id: GameId,
        *,
        title: str | None = None,
        time: str | None = None,
        place: EntityId | None | _Unset = _UNSET,
        members: Sequence[SeatId] | None = None,
        client_key: str | None = None,
    ) -> Game:
        """Update the shared scene. Members, when given, are exactly the character seats present in it."""
        game = await self._active(game_id)
        if client_key and await self.game_events.by_client_key(game.id, client_key):
            return game
        next_place = game.scene.place if isinstance(place, _Unset) else place
        if next_place is not None and (await self.game_service.version(game)).content.entity(next_place) is None:
            raise ValidationError("Unknown scene document.")
        seats = await self.seats.for_game(game.id)
        gm = gm_seat(seats)
        if members is not None:
            if set(members) - {s.id for s in seats if s.role != "gm"}:
                raise ValidationError("Unknown scene member.")
            for s in seats:
                if s.role != "gm" and (s.id in members) != s.on_scene:
                    await self.seats.save(
                        s.model_copy(update={"on_scene": s.id in members, "updated_at": self.clock.now()})
                    )
        scene = Scene(
            title=title.strip() if title is not None else game.scene.title,
            time=time.strip() if time is not None else game.scene.time,
            place=next_place,
        )
        place_changed = scene.place != game.scene.place
        present = {s.id for s in await self.seats.for_game(game.id) if s.on_scene}
        queue = tuple(i for i in game.pending_speakers if i in present)
        game = await self._save(game.model_copy(update={"scene": scene, "pending_speakers": queue}))
        heading = ", ".join(x for x in (scene.title, scene.time) if x)
        if heading or place_changed:
            await self._append(
                game,
                "scene",
                heading,
                await self.scene_visibility(game),
                author=gm.id,
                detail=EventDetail(doc=scene.place),
                key=client_key,
            )
        return game

    async def validate_speakers(self, game: Game, seat_ids: Sequence[SeatId]) -> tuple[SeatId, ...]:
        seats = await self.seats.for_game(game.id)
        if not seat_ids or set(seat_ids) - {s.id for s in seats if s.role != "gm" and s.on_scene}:
            raise ValidationError("Call on seats present in the scene.")
        return tuple(dict.fromkeys(seat_ids))

    async def call_on(self, game_id: GameId, seat_ids: Sequence[SeatId]) -> Game:
        game = await self._active(game_id)
        queue = await self.validate_speakers(game, seat_ids)
        return await self._save(game.model_copy(update={"pending_speakers": queue}))

    async def set_pace(self, game_id: GameId, pace: GamePace) -> Game:
        return await self._save((await self._active(game_id)).model_copy(update={"pace": pace}))

    async def request_roll(
        self,
        game_id: GameId,
        seat_id: SeatId,
        reason: str,
        *,
        formula: str,
        comparator: RollComparator = ">=",
        target: int | None = None,
        client_key: str | None = None,
    ) -> GameEvent:
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        parse_formula(formula)
        if game.pending_roll:
            raise ValidationError("An outstanding roll must be fulfilled or cancelled first.")
        seat = await self.game_service.seat(game_id, seat_id)
        if seat.role == "gm" or not seat.on_scene:
            raise ValidationError("Choose an on-scene player or NPC.")
        pending = PendingRoll(
            seat_id=seat.id, reason=_text(reason, 500), formula=formula, target=target, comparator=comparator
        )
        await self._save(game.model_copy(update={"pending_roll": pending}))
        if seat.is_ai:
            return await self.roll(game.id, seat.id, client_key=client_key)
        return await self._append(
            game,
            "system",
            f"{seat.name}: {reason} ({formula})",
            await self.scene_visibility(game),
            author=gm_seat(await self.seats.for_game(game.id)).id,
            key=client_key,
            detail=EventDetail(
                mechanics={"requested_roll": TypeAdapter(JsonValue).validate_python(pending.model_dump())}
            ),
        )

    async def cancel_roll(self, game_id: GameId) -> Game:
        game = await self._active(game_id)
        if game.pending_roll:
            await self._append(game, "system", "The roll request was cancelled.", await self.scene_visibility(game))
        return await self._save(game.model_copy(update={"pending_roll": None}))

    async def roll(self, game_id: GameId, seat_id: SeatId, *, client_key: str | None = None) -> GameEvent:
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        pending = game.pending_roll
        if not pending or pending.seat_id != seat_id:
            raise ValidationError("No roll is pending for this seat.")
        seat = await self.game_service.seat(game_id, seat_id)
        outcome = roll_check(
            self.dice,
            pending.reason,
            pending.target,
            formula=pending.formula,
            comparator=pending.comparator,
            actor=seat.name,
        )
        event = await self._append(
            game,
            "roll",
            f"{seat.name}: {outcome.formula} = {outcome.value}",
            await self.scene_visibility(game),
            author=seat.id,
            detail=EventDetail(roll=outcome, doc=seat.entity_id),
            key=client_key,
        )
        await self._save(game.model_copy(update={"pending_roll": None}))
        return event

    async def gm_roll(
        self,
        game_id: GameId,
        actor: str,
        reason: str = "",
        *,
        formula: str,
        comparator: RollComparator = ">=",
        target: int | None = None,
        secret: bool = False,
        client_key: str | None = None,
    ) -> GameEvent:
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        gm = gm_seat(await self.seats.for_game(game.id))
        actor_name = _text(actor, 100)
        doc = await self._character_doc(game, actor_name)
        outcome = roll_check(
            self.dice, reason, target, formula=formula, comparator=comparator, actor=actor_name, secret=secret
        )
        vis = await self.scene_visibility(game)
        if secret:
            await self._append(
                game,
                "system",
                "The GM rolled behind the screen.",
                vis,
                author=gm.id,
                detail=EventDetail(mechanics={"screen_roll": True}),
            )
            vis = await self._private(game)
        return await self._append(
            game,
            "roll",
            f"{actor}: {formula} = {outcome.value}",
            vis,
            author=gm.id,
            detail=EventDetail(roll=outcome, doc=doc),
            key=client_key,
        )

    async def whisper(
        self, game_id: GameId, seat_id: SeatId, text: str, *, sender: SeatId, client_key: str | None = None
    ) -> GameEvent:
        game = await self._active(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        gm = gm_seat(await self.seats.for_game(game_id))
        if seat.role == "gm" or sender not in (gm.id, seat.id):
            raise ValidationError("Whispers connect one character seat with the GM.")
        return await self._append(
            game,
            "whisper",
            _text(text),
            await self._private(game, seat.id),
            author=sender,
            detail=EventDetail(whisper_seat_id=seat.id),
            key=client_key,
        )

    async def reveal(
        self,
        game_id: GameId,
        seat_id: SeatId,
        title: str,
        text: str,
        *,
        also: Sequence[SeatId] = (),
        doc: EntityId | None = None,
        client_key: str | None = None,
    ) -> KnowledgeEntry:
        game = await self._active(game_id)
        if client_key and (hit := await self.game_knowledge.by_client_key(game_id, client_key)):
            return hit
        if doc is not None and (await self.game_service.version(game)).content.entity(doc) is None:
            raise ValidationError("Unknown clue document.")
        gm = gm_seat(await self.seats.for_game(game_id))
        readers = tuple(dict.fromkeys((seat_id, *also)))
        members = [await self.game_service.seat(game.id, i) for i in readers]
        if any(s.role == "gm" for s in members):
            raise ValidationError("Give a clue to character seats.")
        title, text = _text(title, 160), _text(text)
        now = self.clock.now()
        pages = []
        for reader in readers:
            page = KnowledgeEntry(
                id=new_knowledge_id(),
                game_id=game_id,
                seat_id=reader,
                title=title,
                text=text,
                source="revealed",
                client_key=client_key if not pages else None,
                created_at=now,
                updated_at=now,
            )
            await self.game_knowledge.add(page)
            self.collector.collect(KnowledgeChanged(game_id=game_id, seat_id=reader))
            pages.append(page)
        await self._append(
            game,
            "reveal",
            text,
            await self._private(game, *readers),
            author=gm.id,
            detail=EventDetail(knowledge_title=title, shared=readers, doc=doc),
            key=client_key,
        )
        return pages[0]

    async def write_note(self, game_id: GameId, seat_id: SeatId, markdown: str) -> Seat:
        game = await self.game_service.game(game_id)
        seat = await self.game_service.seat(game.id, seat_id)
        if seat.note == markdown:
            return seat
        seat = seat.model_copy(update={"note": markdown, "updated_at": self.clock.now()})
        await self.seats.save(seat)
        await self._append(
            game,
            "note",
            markdown,
            await self._private(game, seat.id) if seat.role != "gm" else await self._private(game),
            author=seat.id,
        )
        return seat

    async def write_gm_notes(self, game_id: GameId, *, notes: str | None = None, plan: str | None = None) -> None:
        game = await self.game_service.game(game_id)
        gm = gm_seat(await self.seats.for_game(game.id))
        if notes is not None:
            await self.write_note(game_id, gm.id, notes)
        if plan is not None and game.plan != plan:
            await self._save(game.model_copy(update={"plan": plan}))
            await self._append(
                game,
                "note",
                plan,
                await self._private(game),
                author=gm.id,
                detail=EventDetail(mechanics={"document": "plan"}),
            )

    async def assign(self, game_id: GameId, seat_id: SeatId, occupant: Occupant) -> Seat:
        game = await self._active(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        if seat.occupant == occupant:
            return seat
        if seat.role == "gm" and occupant.kind == "human" and not occupant.principal_id:
            raise ValidationError("The GM seat needs a controller.")
        if occupant.principal_id:
            for other in await self.seats.for_game(game_id):
                if other.id != seat_id and other.occupant.principal_id == occupant.principal_id:
                    await self._change_controller(game, other.model_copy(update={"occupant": Occupant()}))
        return await self._change_controller(game, seat.model_copy(update={"occupant": occupant}))

    async def _change_controller(self, game: Game, seat: Seat) -> Seat:
        updated = seat.model_copy(update={"updated_at": self.clock.now()})
        await self.seats.save(updated)
        await self._append(
            game,
            "system",
            f"{seat.name} is controlled by {seat.occupant.kind}.",
            await self._private(game, seat.id),
            detail=EventDetail(mechanics={"controller_changed": seat.id}),
        )
        self.collector.collect(SeatChanged(game_id=game.id, seat_id=seat.id))
        return updated

    async def set_model(self, game_id: GameId, seat_id: SeatId, model_id: str | None) -> None:
        seat = await self.game_service.seat(game_id, seat_id)
        if seat.model_id != model_id:
            await self._change_controller(await self._active(game_id), seat.model_copy(update={"model_id": model_id}))

    async def set_state(self, game_id: GameId, seat_id: SeatId | None, key: str, value: JsonValue) -> GameEvent:
        game = await self._active(game_id)
        key = _text(key, 120)
        seat = await self.game_service.seat(game_id, seat_id) if seat_id else None
        previous = await self.game_state.get(game_id, seat_id, key)
        await self.game_state.put(
            StateItem(game_id=game.id, seat_id=seat_id, key=key, value=value, updated_at=self.clock.now())
        )
        vis = await self._private(game, seat_id) if seat_id else await self.scene_visibility(game)
        return await self._append(
            game,
            "state",
            f"{key} = {json.dumps(value, ensure_ascii=False)}",
            vis,
            detail=EventDetail(
                state=StateChange(
                    key=key,
                    value=value,
                    previous=previous.value if previous else None,
                    seat_id=seat_id,
                    seat_name=seat.name if seat else "",
                )
            ),
        )

    async def prepare_calculation(self, game_id: GameId, code: str, reason: str) -> tuple[CalcResult, int]:
        game = await self._active(game_id)
        events = await self.game_events.visible(game_id, None)
        states = await self.game_state.for_game(game_id)
        seats = await self.seats.for_game(game_id)
        personal = {s.name: {i.key: i.value for i in states if i.seat_id == s.id} for s in seats if s.role != "gm"}
        state = {"seats": personal, "game": {i.key: i.value for i in states if i.seat_id is None}}
        docs = {e.name: e.attributes for e in (await self.game_service.version(game)).content.entities}
        calc = await asyncio.to_thread(
            run_calculation,
            code,
            docs=docs,
            state=state,
            rolls=[e.detail.roll.value for e in events if e.detail.roll],
            reason=reason,
        )
        if calc.error:
            raise ValidationError(calc.error)
        return calc, events[-1].seq if events else 0

    async def record_calculation(
        self,
        game_id: GameId,
        calc: CalcResult,
        *,
        expected_seq: int,
        client_key: str | None = None,
        secret: bool = False,
    ) -> GameEvent:
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        if await self.game_events.last_seq(game.id) != expected_seq:
            raise ValidationError("State changed during calculation. Read the latest values and calculate again.")
        seats = await self.seats.for_game(game_id)
        by_name = {s.name: s.id for s in seats if s.role != "gm"}
        result = calc.result
        edits: JsonValue = result.get("apply", []) if isinstance(result, dict) else []
        if not isinstance(edits, list):
            raise ValidationError("apply must be a list of state edits.")
        changes: list[tuple[SeatId | None, str, JsonValue]] = []
        for edit in edits:
            if not isinstance(edit, dict) or not isinstance(edit.get("key"), str) or "value" not in edit:
                raise ValidationError("Each edit requires key and value, with optional seat.")
            name = edit.get("seat")
            if name is not None and (not isinstance(name, str) or name not in by_name):
                raise ValidationError(f"Unknown seat {name!r}.")
            changes.append((by_name[name] if isinstance(name, str) else None, _text(edit["key"], 120), edit["value"]))
        for sid, key, value in changes:
            await self.set_state(game_id, sid, key, value)
        gm = gm_seat(seats)
        event = await self._append(
            game,
            "calculation",
            json.dumps(result, ensure_ascii=False),
            await self._private(game),
            author=gm.id,
            detail=EventDetail(
                mechanics={"code": calc.code, "reason": calc.reason, "result": result, "committed_edits": len(changes)}
            ),
            key=client_key,
        )
        public = result.get("result") if isinstance(result, dict) else result
        if not secret and not any(i[0] for i in changes) and isinstance(public, (int, float, bool)):
            await self._append(
                game,
                "calculation",
                str(public),
                await self.scene_visibility(game),
                author=gm.id,
                detail=EventDetail(mechanics={"reason": calc.reason, "result": public}),
            )
        return event

    async def end(self, game_id: GameId, *, outcome: str = "") -> Game:
        game = await self._active(game_id)
        gm = gm_seat(await self.seats.for_game(game_id))
        await self._append(
            game, "system", outcome or "The game has ended.", await self.scene_visibility(game), author=gm.id
        )
        return await self._save(
            game.model_copy(update={"status": "ended", "pending_roll": None, "pending_speakers": ()})
        )
