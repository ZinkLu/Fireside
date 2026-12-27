"""Domain actions shared by human controllers and agent tools."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, overload

from fireside_dice import Dice
from fireside_docs.body_images import ASSET_PREFIX, extract_body_images
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.events import EventCollector
from pydantic import JsonValue, TypeAdapter

from fireside_models.events import GameEventAppended, GameUpdated, SeatChanged
from fireside_models.ids import EntityId, GameId, MediaAssetId, SeatId, new_game_event_id
from fireside_models.module import ModuleContent
from fireside_models.play import (
    CalcResult,
    ChannelState,
    EventDetail,
    EventKind,
    EventVisibility,
    Game,
    GameEvent,
    GamePace,
    GmAction,
    Occupant,
    RollAction,
    RollComparator,
    Scene,
    Seat,
    SpeakAction,
    StateChange,
    StateItem,
    VoiceAction,
    WaitingAction,
)
from fireside_models.rule import RuleSnapshot
from fireside_models.world import Entity
from fireside_play.calculator import run_calculation
from fireside_play.dice import parse_formula, roll_check
from fireside_play.limits import (
    MAX_ACTOR_NAME_CHARS,
    MAX_CALC_REASON_CHARS,
    MAX_CLUE_TITLE_CHARS,
    MAX_DIRECTOR_INSTRUCTION_CHARS,
    MAX_NOTE_CHARS,
    MAX_PROSE_CHARS,
    MAX_ROLL_BASIS_CHARS,
    MAX_ROLL_REASON_CHARS,
    MAX_SCENE_FIELD_CHARS,
    MAX_STATE_KEY_CHARS,
)
from fireside_play.live import calculation_docs, checked_attribute, module_doc_refs
from fireside_play.overlay import Library, LibraryDoc, library, module_docs
from fireside_play.public_output import Segment
from fireside_play.service.games import gm_seat, judgment_due
from fireside_store.repos.games import (
    GameEventRepository,
    GameRepository,
    GameStateRepository,
    SeatRepository,
)
from fireside_store.repos.rules import RuleRepository
from fireside_store.repos.world import WorldRepository

if TYPE_CHECKING:
    from fireside_play.service.games import GameService


@overload
def user_key(owner: str, client_key: str, operation: str) -> str: ...
@overload
def user_key(owner: str, client_key: None, operation: str) -> None: ...
def user_key(owner: str, client_key: str | None, operation: str) -> str | None:
    return f"u:{owner}:{operation}:{client_key}" if client_key else None


def _text(value: str, limit: int = MAX_PROSE_CHARS) -> str:
    value = value.strip()
    if not value or len(value) > limit:
        raise ValidationError(f"Supply text between 1 and {limit} characters.")
    return value


def _optional_text(value: str, limit: int, label: str = "Text") -> str:
    cleaned = value.strip()
    if len(cleaned) > limit:
        raise ValidationError(f"{label} must be at most {limit} characters.")
    return cleaned


def prose(value: str, limit: int = MAX_PROSE_CHARS) -> str:
    """Validate prose and return it as the Markdown an event stores.

    Readers take prose one beat at a time, split at its blank lines when the story plays it back; the text itself
    carries no beat markup and the event stores no beats.
    """
    return _text(value, limit)


class _Unset:
    pass


_UNSET = _Unset()
_ASSET_ID_PREFIX = "med_"

#: A sandbox return value can include discarded mutations or pre-edit values, so it is never a receipt of state.
CALCULATION_RESULT_NOTE = (
    "Only committed_edits are saved. Direct changes to docs or rolls are discarded. "
    "result is calculation output, not the saved document attributes."
)


@dataclass(frozen=True, slots=True)
class ResolvedDocumentImage:
    doc_id: EntityId | None
    image_id: MediaAssetId | None
    label: str


def _committed_edit(change: StateChange, *, cleared: bool) -> dict[str, JsonValue]:
    """One committed edit as the GM verifies it: the document, the stored key and the live value before and after.
    Clearing a runtime value restores the frozen attribute, which becomes the value."""
    edit: dict[str, JsonValue] = {
        "doc": change.doc_name,
        "key": change.key,
        "previous": change.previous,
        "value": change.value,
    }
    if cleared:
        edit["cleared"] = True
    return edit


def seated_speaker_hint(seat: Seat) -> str:
    """Explain why a seated character cannot be voiced, where they are and how to give them the floor instead."""
    controller = "an AI controller" if seat.is_ai else "a human player"
    lead = (
        f"{seat.name} is a seated cast member with their own controller ({controller}), not an unseated extra: "
        "only that controller writes their words, decisions and actions."
    )
    if seat.on_scene:
        return f"{lead} {seat.name} is on scene: call on them to give them the floor."
    return (
        f"{lead} {seat.name} is off scene: if the fiction has them physically present, bring them on scene first and "
        "then call on them; otherwise leave them out of this beat."
    )


#: The Judge rules between two queued actions; until it has, the next seat cannot take its turn.
JUDGING = "The GM is deciding whether to step in first. Try again in a moment."
#: Events that change the live inputs a calculation reads (document attributes, shared state, or rolls).
_CALCULATION_INPUT_KINDS: tuple[EventKind, ...] = ("state", "roll")


def _with_floor(game: Game, waiting: Sequence[WaitingAction], channel: ChannelState | None = None) -> Game:
    """The game with these actions queued in order, closed by the GM sentinel the system maintains.

    No judgment stays due once nothing waits: the GM then holds the floor and reads the turn itself.
    """
    channel = channel or game.channel
    if not waiting and channel.unjudged_seq:
        channel = channel.model_copy(update={"unjudged_seq": 0})
    return game.model_copy(update={"floor_queue": (*waiting, GmAction()), "channel": channel})


def _owed_rolls(waiting: Sequence[WaitingAction]) -> int:
    """How many rolls lead the queue; a new roll request joins them, ahead of any speaker."""
    return next((index for index, action in enumerate(waiting) if not isinstance(action, RollAction)), len(waiting))


def _reject_asset_ref(value: str | None, field_name: str) -> None:
    if not value:
        return
    cleaned = value.strip()
    if cleaned.startswith(_ASSET_ID_PREFIX) or cleaned.startswith(ASSET_PREFIX):
        raise ValidationError(
            f"Reference {field_name} by document path/name and image label or 1-based index, not by asset ID."
        )


def _select_by_label(doc: Entity, module_doc_id: EntityId | None, selector: str) -> ResolvedDocumentImage:
    body_imgs = extract_body_images(doc.body_markdown)
    lower = selector.casefold()
    if lower in ("avatar", "portrait", "cover"):
        if not doc.avatar_ref:
            raise ValidationError(f"Document {doc.name!r} has no avatar image.")
        return ResolvedDocumentImage(doc_id=module_doc_id, image_id=MediaAssetId(doc.avatar_ref), label=doc.name)
    if selector.isdigit():
        idx = int(selector)
        if 1 <= idx <= len(body_imgs):
            chosen = body_imgs[idx - 1]
            return ResolvedDocumentImage(
                doc_id=module_doc_id, image_id=MediaAssetId(chosen.asset_id), label=chosen.alt.strip() or doc.name
            )
        msg = (
            f"Image index {idx} is out of range for {doc.name!r} (1..{len(body_imgs)})."
            if body_imgs
            else f"Document {doc.name!r} has no body images."
        )
        raise ValidationError(msg)
    for matches in (
        [img for img in body_imgs if img.alt.strip().casefold() == lower],
        [img for img in body_imgs if lower in img.alt.strip().casefold()],
    ):
        if len(matches) == 1:
            chosen = matches[0]
            return ResolvedDocumentImage(
                doc_id=module_doc_id, image_id=MediaAssetId(chosen.asset_id), label=chosen.alt.strip() or doc.name
            )
        if len(matches) > 1:
            raise ValidationError(f"Ambiguous image label {selector!r} in {doc.name!r}; use a 1-based index.")
    raise ValidationError(f"No image matching {selector!r} in {doc.name!r}.")


def _select_default_image(doc: Entity, module_doc_id: EntityId | None, *, require_image: bool) -> ResolvedDocumentImage:
    if not require_image and module_doc_id is not None:
        return ResolvedDocumentImage(doc_id=module_doc_id, image_id=None, label=doc.name)
    if doc.avatar_ref:
        return ResolvedDocumentImage(doc_id=module_doc_id, image_id=MediaAssetId(doc.avatar_ref), label=doc.name)
    body_imgs = extract_body_images(doc.body_markdown)
    if len(body_imgs) == 1:
        chosen = body_imgs[0]
        return ResolvedDocumentImage(
            doc_id=module_doc_id, image_id=MediaAssetId(chosen.asset_id), label=chosen.alt.strip() or doc.name
        )
    if len(body_imgs) > 1:
        raise ValidationError(
            f"Document {doc.name!r} has multiple body images; specify an image label or 1-based index."
        )
    if require_image:
        raise ValidationError(f"Document {doc.name!r} has no images.")
    return ResolvedDocumentImage(doc_id=module_doc_id, image_id=None, label=doc.name)


class TableService(BaseService):
    clock: Clock
    collector: EventCollector
    games: GameRepository
    seats: SeatRepository
    game_events: GameEventRepository
    game_state: GameStateRepository
    worlds: WorldRepository
    rule_snapshots: RuleRepository
    dice: Dice
    game_service: GameService

    async def _resolve_source_doc(
        self, content: ModuleContent, source_snapshot_id: str, doc_ref: str | None
    ) -> tuple[Entity, EntityId | None]:
        if source_snapshot_id not in {source.snapshot_id for source in content.sources}:
            raise ValidationError("Unknown world source snapshot.")
        target_id = EntityId((doc_ref or "").strip())
        if not target_id:
            raise ValidationError("Supply a document ID for this world source.")
        for entity in content.play_entities:
            if entity.source and (entity.source.snapshot_id, entity.source.document_id) == (
                source_snapshot_id,
                target_id,
            ):
                return entity, entity.id
        world_doc = await self.worlds.source_document(source_snapshot_id, target_id)
        if world_doc is None:
            raise ValidationError("Unknown world document.")
        return world_doc, None

    async def _library(self, game: Game, content: ModuleContent) -> Library:
        """Every document the game can read: its module version over its bound worlds over its rule snapshot."""
        world = await self.worlds.search_sources([source.snapshot_id for source in content.sources], "")
        rule = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        return library(game.module_version_id, content, world, rule)

    async def _load(self, chosen: LibraryDoc) -> Entity:
        entity = chosen.entity or await self.worlds.source_document(chosen.snapshot_id, EntityId(chosen.doc_id))
        if entity is None:
            raise ValidationError("Unknown world document.")
        return entity

    async def resolve_doc(self, game: Game, ref: str) -> tuple[LibraryDoc, Entity]:
        """The frozen document a reference reads across the game's module version, bound worlds and rule snapshot.

        A path, a document ID, a unique name or a unique alias reads it, with no qualifier. A world document the
        module version refers to or rewrites reads as that module document. Nothing is changed by a refusal.
        """
        content = (await self.game_service.version(game)).content
        # A module path needs no other layer: it is read before the worlds and rules are loaded.
        chosen = Library(module_docs(game.module_version_id, content)).at(ref)
        if chosen is None:
            chosen = (await self._library(game, content)).resolve(ref)
        return chosen, await self._load(chosen)

    async def resolve_frozen_doc(
        self,
        game: Game,
        doc_ref: str | None,
        *,
        default_doc_id: EntityId | None = None,
        source_snapshot_id: str | None = None,
    ) -> tuple[Entity, EntityId | None]:
        """A frozen document and, when it is a module document, the ID that holds its runtime attributes."""
        if source_snapshot_id:
            content = (await self.game_service.version(game)).content
            return await self._resolve_source_doc(content, source_snapshot_id, doc_ref)
        if doc_ref is None or not doc_ref.strip():
            if default_doc_id is None:
                raise ValidationError("Specify a frozen document when selecting an image.")
            current = (await self.game_service.version(game)).content.play_entity(default_doc_id)
            if current is None:
                raise ValidationError("Unknown scene document.")
            return current, current.id
        chosen, entity = await self.resolve_doc(game, doc_ref)
        return entity, EntityId(chosen.doc_id) if chosen.layer == "module" else None

    async def resolve_document_image(
        self,
        game: Game,
        *,
        doc_ref: str | None = None,
        image_ref: str | None = None,
        default_doc_id: EntityId | None = None,
        source_snapshot_id: str | None = None,
        require_image: bool = False,
    ) -> ResolvedDocumentImage:
        """Resolve a GM-readable frozen document and optional body/avatar image selector to a server asset."""
        _reject_asset_ref(doc_ref, "doc")
        _reject_asset_ref(image_ref, "image")
        doc, module_doc_id = await self.resolve_frozen_doc(
            game, doc_ref, default_doc_id=default_doc_id, source_snapshot_id=source_snapshot_id
        )
        selector = image_ref.strip() if image_ref is not None else ""
        if selector:
            return _select_by_label(doc, module_doc_id, selector)
        return _select_default_image(doc, module_doc_id, require_image=require_image)

    async def character_doc(self, game: Game, name: str) -> EntityId | None:
        """Resolve a speaker or roll actor name case-insensitively against frozen character names and aliases.

        A name exactly one character carries wins, else an alias exactly one carries; anything else matches none.
        """
        query = name.strip().casefold()
        if not query:
            return None
        content = (await self.game_service.version(game)).content
        characters = [entity for entity in content.play_entities if entity.doc_type == "character"]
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
        self.collector.collect(GameUpdated(game_id=game.id, ended=game.status == "ended"))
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
        """Publish a human controller's turn: its speech, then its action, then the floor moves on."""
        game = await self._active(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        if client_key and (done := await self.game_events.by_client_key(game_id, client_key)):
            return (done,)
        segments: list[Segment] = [("speech", speech), ("action", action)]
        # The submission's key marks its first event, which is how a retried submission finds it.
        return await self._speak(game, seat, [(kind, text) for kind, text in segments if text.strip()], [client_key])

    async def post_segments(
        self, game_id: GameId, seat_id: SeatId, segments: Sequence[Segment]
    ) -> tuple[GameEvent, ...]:
        """Publish an AI seat's turn as ordered speech and action events, then move the floor on once.

        Each segment becomes one event, in the order the seat wrote them, so an action, a line and another action read
        as they happened. The turn publishes them in the same write that saves its session, so no retry can find them
        and they carry no idempotency key.
        """
        game = await self._active(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        return await self._speak(game, seat, segments, [])

    async def _speak(
        self, game: Game, seat: Seat, segments: Sequence[Segment], keys: Sequence[str | None]
    ) -> tuple[GameEvent, ...]:
        """Append a seat's turn on the main stage and pass the floor to whoever waits next."""
        if seat.role == "gm" or not seat.on_scene:
            raise ValidationError("Only an on-scene character can speak on the main stage.")
        if game.pace == "paused":
            raise ValidationError("The GM paused the table.")
        head = game.floor_head
        if not isinstance(head, SpeakAction) or head.seat_id != seat.id:
            raise ValidationError("Wait until the GM gives this seat the floor.")
        gm = gm_seat(await self.seats.for_game(game.id))
        if judgment_due(game, gm):
            raise PreconditionFailed(ErrorCode.E_NOT_YOUR_TURN, JUDGING)
        if not segments:
            raise ValidationError("Supply speech or an action.")
        bodies = [(kind, prose(text)) for kind, text in segments]
        vis = await self.scene_visibility(game)
        events = [
            await self._append(
                game,
                kind,
                body,
                vis,
                author=seat.id,
                detail=EventDetail(doc=seat.entity_id),
                key=keys[index] if index < len(keys) else None,
            )
            for index, (kind, body) in enumerate(bodies)
        ]
        rest = game.waiting[1:]
        # Others still wait: on a World Interpreter table the Judge rules on this turn before the next action.
        unjudged = events[0].seq if rest and gm.is_ai else 0
        await self._save(_with_floor(game, rest, game.channel.model_copy(update={"unjudged_seq": unjudged})))
        return tuple(events)

    async def pass_turn(self, game_id: GameId, seat_id: SeatId) -> Game:
        """Keep this seat's character silent on its turn and give the floor to whoever waits next.

        The silence is the character's own beat on the main stage: a scene event by the seat, which the GM and everyone
        on scene receive as they would its words. The turn is spent, not deferred, and a silence is never judged, so the
        next queued action follows at once.
        """
        game = await self._active(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        if seat.role == "gm" or not seat.on_scene:
            raise ValidationError("Only an on-scene character can stay silent on its turn.")
        head = game.floor_head
        if game.pace == "paused" or isinstance(head, RollAction):
            raise ValidationError("The table cannot pass while paused or waiting for a roll.")
        if not isinstance(head, SpeakAction) or head.seat_id != seat_id:
            raise ValidationError("It is not this seat's turn to speak.")
        if judgment_due(game, gm_seat(await self.seats.for_game(game.id))):
            raise PreconditionFailed(ErrorCode.E_NOT_YOUR_TURN, JUDGING)
        await self._append(
            game,
            "system",
            f"{seat.name} stays silent.",
            await self.scene_visibility(game),
            author=seat.id,
            detail=EventDetail(mechanics={"silence": True}),
        )
        return await self._save(_with_floor(game, game.waiting[1:]))

    async def post_voice(
        self, game_id: GameId, voice: VoiceAction, segments: Sequence[Segment], *, client_key: str | None = None
    ) -> tuple[GameEvent, ...]:
        """Publish the line of the unseated figure at the head of the floor queue, then move the floor on once.

        The GM voices the figure, so each segment becomes a GM event in the order written, labelled with the figure's
        name and its character document. The Narrator's own voice is never judged, so no Judge ruling follows it, and a
        figure with nothing to say simply yields the floor. With a client key, segment i is stored under
        `{client_key}:{i}`, so a retried line returns the events it already published.
        """
        game = await self._active(game_id)
        keys = [f"{client_key}:{index}" for index in range(len(segments))] if client_key else []
        if keys and (await self.game_events.by_client_key(game_id, keys[0])) is not None:
            found = [await self.game_events.by_client_key(game_id, key) for key in keys]
            return tuple(event for event in found if event is not None)
        if game.pace == "paused":
            raise ValidationError("The GM paused the table.")
        if game.floor_head != voice:
            raise ValidationError("The floor has moved on from this figure.")
        seats = await self.seats.for_game(game.id)
        gm = gm_seat(seats)
        if judgment_due(game, gm):
            raise PreconditionFailed(ErrorCode.E_NOT_YOUR_TURN, JUDGING)
        bodies = [(kind, prose(text)) for kind, text in segments]
        vis = await self.scene_visibility(game)
        events = [
            await self._append(
                game,
                kind,
                body,
                vis,
                author=gm.id,
                detail=EventDetail(voice=voice.name, doc=voice.doc),
                key=keys[index] if index < len(keys) else None,
            )
            for index, (kind, body) in enumerate(bodies)
        ]
        await self._save(_with_floor(game, game.waiting[1:]))
        return tuple(events)

    async def table_talk(
        self, game_id: GameId, text: str, *, sender: SeatId | None = None, client_key: str | None = None
    ) -> GameEvent:
        game = await self.game_service.game(game_id)
        return await self._append(game, "ooc", _text(text), EventVisibility(kind="ooc"), author=sender, key=client_key)

    async def narrate(
        self,
        game_id: GameId,
        text: str = "",
        *,
        doc: str | None = None,
        image: str | None = None,
        source_snapshot_id: str | None = None,
        visibility: EventVisibility | None = None,
        client_key: str | None = None,
    ) -> GameEvent:
        game = await self._active(game_id)
        gm = gm_seat(await self.seats.for_game(game.id))
        has_media_ref = bool((doc and doc.strip()) or (image and image.strip()))
        if has_media_ref:
            resolved = await self.resolve_document_image(
                game,
                doc_ref=doc,
                image_ref=image,
                source_snapshot_id=source_snapshot_id,
                require_image=True,
            )
            body = prose(text.strip() or resolved.label)
            detail = EventDetail(doc=resolved.doc_id, image=resolved.image_id)
        else:
            body = prose(text)
            detail = EventDetail()
        vis = visibility if visibility is not None else await self.scene_visibility(game)
        return await self._append(game, "narration", body, vis, author=gm.id, detail=detail, key=client_key)

    async def speak_as(
        self, game_id: GameId, name: str, *, speech: str = "", action: str = "", client_key: str | None = None
    ) -> tuple[GameEvent, ...]:
        game = await self._active(game_id)
        seats = await self.seats.for_game(game_id)
        name = _text(name, MAX_ACTOR_NAME_CHARS)
        seated = next(
            (s for s in seats if s.role != "gm" and name.casefold() in {n.casefold() for n in (s.name, *s.aliases)}),
            None,
        )
        if seated is not None:
            raise ValidationError(seated_speaker_hint(seated))
        if not speech.strip() and not action.strip():
            raise ValidationError("Supply speech or action.")
        vis = await self.scene_visibility(game)
        doc = await self.character_doc(game, name)
        out = []
        pairs: list[tuple[EventKind, str]] = [("speech", speech), ("action", action)]
        for kind, text in pairs:
            if text.strip():
                out.append(
                    await self._append(
                        game,
                        kind,
                        prose(text),
                        vis,
                        author=gm_seat(seats).id,
                        detail=EventDetail(voice=name, doc=doc),
                        key=f"{client_key}:{kind}" if client_key else None,
                    )
                )
        return tuple(out)

    async def _next_scene_visuals(
        self,
        game: Game,
        place: str | None | _Unset,
        image: str | None | _Unset,
        source_snapshot_id: str | None,
    ) -> tuple[EntityId | None, MediaAssetId | None]:
        place_unset = isinstance(place, _Unset)
        image_unset = isinstance(image, _Unset)
        place_str = None if place_unset or place is None else place.strip()
        image_str = None if image_unset or image is None else image.strip()
        if place_unset and image_unset:
            return game.scene.place, game.scene.image
        if not place_unset and not place_str:
            if image_str:
                raise ValidationError("Specify a frozen document when selecting a scene image.")
            return None, None
        if not place_unset and place_str:
            resolved = await self.resolve_document_image(
                game,
                doc_ref=place_str,
                image_ref=image_str or None,
                source_snapshot_id=source_snapshot_id,
                require_image=bool(image_str),
            )
            content = (await self.game_service.version(game)).content
            if resolved.doc_id is not None and resolved.doc_id == content.front_page_id:
                raise ValidationError(
                    "The module's title page is public framing, not a location document. Read the opening to find "
                    "the actual location, then use that location document as place for its picture."
                )
            if image_unset and resolved.doc_id is not None and resolved.doc_id == game.scene.place:
                return resolved.doc_id, game.scene.image
            return resolved.doc_id, resolved.image_id
        if not image_str:
            return game.scene.place, None
        resolved = await self.resolve_document_image(
            game,
            image_ref=image_str,
            default_doc_id=game.scene.place,
            source_snapshot_id=source_snapshot_id,
            require_image=True,
        )
        return resolved.doc_id, resolved.image_id

    async def set_scene(
        self,
        game_id: GameId,
        *,
        title: str | None = None,
        time: str | None = None,
        place: str | None | _Unset = _UNSET,
        image: str | None | _Unset = _UNSET,
        source_snapshot_id: str | None = None,
        members: Sequence[SeatId] | None = None,
        add_members: Sequence[SeatId] = (),
        remove_members: Sequence[SeatId] = (),
        client_key: str | None = None,
    ) -> Game:
        """Update the shared scene and who is present in it.

        `members`, when given, is exactly the set of character seats present; `add_members` and `remove_members`
        then change presence incrementally. A seat that leaves loses the floor actions it still owed, queued or
        suspended. A scene heading event is appended only when the title, time, place or image actually changed,
        while a pure entrance or exit records a GM-only system event. A no-op publishes no update.
        """
        game = await self._active(game_id)
        if client_key and await self.game_events.by_client_key(game.id, client_key):
            return game
        next_place, next_image = await self._next_scene_visuals(game, place, image, source_snapshot_id)
        seats = await self.seats.for_game(game.id)
        gm = gm_seat(seats)
        characters = {s.id for s in seats if s.role != "gm"}
        if (set(members or ()) | set(add_members) | set(remove_members)) - characters:
            raise ValidationError("Unknown scene member.")
        if set(add_members) & set(remove_members):
            raise ValidationError("A seat cannot both enter and leave the scene.")
        present = set(members) if members is not None else {s.id for s in seats if s.role != "gm" and s.on_scene}
        present = (present | set(add_members)) - set(remove_members)
        entered: list[str] = []
        left: list[str] = []
        for s in seats:
            if s.role != "gm" and (s.id in present) != s.on_scene:
                (entered if s.id in present else left).append(s.name)
                await self.seats.save(
                    s.model_copy(update={"on_scene": s.id in present, "updated_at": self.clock.now()})
                )
        scene = Scene(
            title=_optional_text(title, MAX_SCENE_FIELD_CHARS, "Scene title")
            if title is not None
            else game.scene.title,
            time=_optional_text(time, MAX_SCENE_FIELD_CHARS, "Scene time") if time is not None else game.scene.time,
            place=next_place,
            image=next_image,
        )
        # Unseated figures have no presence, so their queued lines stay.
        waiting = [a for a in game.waiting if isinstance(a, VoiceAction) or a.seat_id in present]
        paused = tuple(a for a in game.channel.paused_queue if isinstance(a, VoiceAction) or a.seat_id in present)
        channel = game.channel
        if paused != channel.paused_queue:
            channel = channel.model_copy(
                update={"paused_queue": paused, "judge_reason": channel.judge_reason if paused else ""}
            )
        changed = scene != game.scene
        updated = _with_floor(game.model_copy(update={"scene": scene}), waiting, channel)
        if updated == game and not (entered or left):
            return game
        game = await self._save(updated)
        heading = ", ".join(x for x in (scene.title, scene.time) if x)
        if changed:
            await self._append(
                game,
                "scene",
                heading,
                await self.scene_visibility(game),
                author=gm.id,
                detail=EventDetail(
                    doc=scene.place,
                    image=scene.image,
                    scene_title=scene.title or None,
                    scene_time=scene.time or None,
                ),
                key=client_key,
            )
        elif entered or left:
            changes = [
                f"{label}: {', '.join(names)}" for label, names in (("Entered", entered), ("Left", left)) if names
            ]
            await self._append(
                game, "system", ". ".join(changes), await self._private(game), author=gm.id, key=client_key
            )
        return game

    async def validate_speakers(
        self, game: Game, speakers: Sequence[SpeakAction | VoiceAction]
    ) -> tuple[SpeakAction | VoiceAction, ...]:
        """The speakers in order, each once: seats present in the scene and unseated figures by their names."""
        seats = await self.seats.for_game(game.id)
        present = {s.id for s in seats if s.role != "gm" and s.on_scene}
        if not speakers or any(isinstance(a, SpeakAction) and a.seat_id not in present for a in speakers):
            raise ValidationError("Call on seats present in the scene.")
        checked = (
            a.model_copy(update={"name": _text(a.name, MAX_ACTOR_NAME_CHARS)}) if isinstance(a, VoiceAction) else a
            for a in speakers
        )
        return tuple(dict.fromkeys(checked))

    async def call_on(self, game_id: GameId, seat_ids: Sequence[SeatId]) -> Game:
        """Give the floor to these seats in order, after any roll still owed."""
        return await self.queue_speakers(game_id, [SpeakAction(seat_id=seat_id) for seat_id in seat_ids])

    async def queue_speakers(self, game_id: GameId, speakers: Sequence[SpeakAction | VoiceAction]) -> Game:
        """Give the floor to these speakers in order, after any roll still owed.

        Seats speak for themselves; the Narrator voices each unseated figure in turn. They replace the speakers and
        figures still queued, and a queue suspended by the Judge is closed.
        """
        game = await self._active(game_id)
        queued = await self.validate_speakers(game, speakers)
        rolls = [action for action in game.waiting if isinstance(action, RollAction)]
        channel = game.channel.model_copy(update={"unjudged_seq": 0, "paused_queue": (), "judge_reason": ""})
        return await self._save(_with_floor(game, (*rolls, *queued), channel))

    async def apply_judgment(self, game_id: GameId, *, turn_seq: int, intervene: bool, reason: str) -> Game:
        """Record the Judge's ruling on the seat turn that began at `turn_seq`.

        Either the next queued action proceeds, or an intervention suspends every waiting action and gives the
        GM the floor. A ruling on a turn the floor has already moved past is dropped.
        """
        game = await self.game_service.game(game_id)
        if game.status != "active" or game.channel.unjudged_seq != turn_seq:
            return game
        channel = game.channel.model_copy(update={"unjudged_seq": 0})
        if intervene and game.waiting:
            channel = channel.model_copy(update={"paused_queue": game.waiting, "judge_reason": reason.strip()})
            game = _with_floor(game, (), channel)
        else:
            game = game.model_copy(update={"channel": channel})
        await self._append(
            game,
            "note",
            "Floor judgment",
            await self._private(game),
            detail=EventDetail(
                mechanics={
                    "floor_judgment": {
                        "turn_seq": turn_seq,
                        "decision": "gm_intervene" if intervene else "continue_queue",
                        "paused_queue": [a.model_dump(mode="json") for a in channel.paused_queue],
                        "waiting": [a.model_dump(mode="json") for a in game.waiting],
                    }
                }
            ),
        )
        return await self._save(game)

    async def set_pace(self, game_id: GameId, pace: GamePace) -> Game:
        return await self._save((await self._active(game_id)).model_copy(update={"pace": pace}))

    async def roll_action(
        self,
        game: Game,
        seat_id: SeatId,
        reason: str = "",
        *,
        formula: str,
        comparator: RollComparator = ">=",
        target: int | None = None,
        basis: str = "",
    ) -> RollAction:
        """Validate a check for an on-scene seat, whoever controls it."""
        parse_formula(formula)
        seat = await self.game_service.seat(game.id, seat_id)
        if seat.role == "gm" or not seat.on_scene:
            raise ValidationError("Choose an on-scene player or NPC.")
        return RollAction(
            seat_id=seat.id,
            reason=_optional_text(reason, MAX_ROLL_REASON_CHARS, "Roll reason"),
            formula=formula,
            target=target,
            comparator=comparator,
            basis=_optional_text(basis, MAX_ROLL_BASIS_CHARS, "Roll basis"),
        )

    async def request_roll(
        self,
        game_id: GameId,
        seat_id: SeatId,
        reason: str = "",
        *,
        formula: str,
        comparator: RollComparator = ">=",
        target: int | None = None,
        basis: str = "",
        client_key: str | None = None,
    ) -> GameEvent:
        """Queue one check and return its request event; the roller's controller fulfils it at the head."""
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        roll = await self.roll_action(
            game, seat_id, reason, formula=formula, comparator=comparator, target=target, basis=basis
        )
        (event,) = await self.request_rolls(game_id, (roll,), client_key=client_key)
        return event

    async def request_rolls(
        self, game_id: GameId, rolls: Sequence[RollAction], *, client_key: str | None = None
    ) -> tuple[GameEvent, ...]:
        """Queue validated checks in order and record each request on the scene.

        They join the rolls already owed, ahead of any queued speaker, and are fulfilled one at a time as each
        reaches the head of the floor queue: a human rolls on their own click, the worker rolls for an AI seat.
        """
        game = await self._active(game_id)
        seats = {seat.id: seat for seat in await self.seats.for_game(game.id)}
        # A check validated earlier in a Narrator beat is applied with its narration; its roller must still be on scene.
        present = {seat.id for seat in seats.values() if seat.role != "gm" and seat.on_scene}
        if not rolls or any(roll.seat_id not in present for roll in rolls):
            raise ValidationError("Choose an on-scene player or NPC.")
        waiting = game.waiting
        lead = _owed_rolls(waiting)
        game = await self._save(_with_floor(game, (*waiting[:lead], *rolls, *waiting[lead:])))
        vis = await self.scene_visibility(game)
        gm = gm_seat(tuple(seats.values()))
        events = []
        for index, roll in enumerate(rolls):
            request = f"{roll.reason} ({roll.formula})" if roll.reason else roll.formula
            events.append(
                await self._append(
                    game,
                    "system",
                    f"{seats[roll.seat_id].name}: {request}",
                    vis,
                    author=gm.id,
                    key=f"{client_key}:{index}" if client_key and index else client_key,
                    detail=EventDetail(
                        mechanics={"requested_roll": TypeAdapter(JsonValue).validate_python(roll.pending.model_dump())}
                    ),
                )
            )
        return tuple(events)

    async def cancel_roll(self, game_id: GameId) -> Game:
        """Withdraw the roll request at the front of the floor queue, if one is owed."""
        game = await self._active(game_id)
        waiting = game.waiting
        index = next((i for i, action in enumerate(waiting) if isinstance(action, RollAction)), None)
        if index is None:
            return game
        await self._append(game, "system", "The roll request was cancelled.", await self.scene_visibility(game))
        return await self._save(_with_floor(game, (*waiting[:index], *waiting[index + 1 :])))

    async def roll(self, game_id: GameId, seat_id: SeatId, *, client_key: str | None = None) -> GameEvent:
        """Fulfil the roll at the head of the floor queue; the next action then holds the floor."""
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        head = game.floor_head
        if not isinstance(head, RollAction) or head.seat_id != seat_id:
            queued = any(isinstance(action, RollAction) and action.seat_id == seat_id for action in game.waiting)
            raise ValidationError(
                "Another action comes before this seat's roll." if queued else "No roll is pending for this seat."
            )
        seat = await self.game_service.seat(game_id, seat_id)
        outcome = roll_check(
            self.dice,
            head.reason,
            head.target,
            formula=head.formula,
            comparator=head.comparator,
            actor=seat.name,
        ).model_copy(update={"basis": head.basis})
        event = await self._append(
            game,
            "roll",
            f"{seat.name}: {outcome.formula} = {outcome.value}",
            await self.scene_visibility(game),
            author=seat.id,
            detail=EventDetail(roll=outcome, doc=seat.entity_id),
            key=client_key,
        )
        await self._save(_with_floor(game, game.waiting[1:]))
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
        basis: str = "",
        client_key: str | None = None,
    ) -> GameEvent:
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        gm = gm_seat(await self.seats.for_game(game.id))
        actor_name = _text(actor, MAX_ACTOR_NAME_CHARS)
        clean_reason = _optional_text(reason, MAX_ROLL_REASON_CHARS, "Roll reason")
        clean_basis = _optional_text(basis, MAX_ROLL_BASIS_CHARS, "Roll basis")
        doc = await self.character_doc(game, actor_name)
        outcome = roll_check(
            self.dice, clean_reason, target, formula=formula, comparator=comparator, actor=actor_name, secret=secret
        ).model_copy(update={"basis": clean_basis})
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
        *,
        seats: Sequence[SeatId] = (),
        title: str = "",
        text: str = "",
        doc: str | None = None,
        image: str | None = None,
        source_snapshot_id: str | None = None,
        client_key: str | None = None,
    ) -> GameEvent:
        """Give a clue: publicly to the scene without recipients, otherwise privately to exactly those seats.

        The reveal event is the only record; recipients decide whether to share a private clue.
        """
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        doc_id: EntityId | None = None
        image_id: MediaAssetId | None = None
        label = ""
        if image and image.strip():
            resolved = await self.resolve_document_image(
                game,
                doc_ref=doc,
                image_ref=image,
                source_snapshot_id=source_snapshot_id,
                require_image=True,
            )
            doc_id, image_id, label = resolved.doc_id, resolved.image_id, resolved.label
        elif doc and doc.strip():
            # A clue shows an image only when one is asked for: no image of a world or rule document is picked for
            # it, so a document with several images still gives a clue by its text.
            _reject_asset_ref(doc, "doc")
            found, doc_id = await self.resolve_frozen_doc(game, doc, source_snapshot_id=source_snapshot_id)
            label = found.name
        if not text.strip() and doc_id is None and image_id is None:
            raise ValidationError("Supply clue text, a document or an image.")
        all_seats = await self.seats.for_game(game_id)
        gm = gm_seat(all_seats)
        readers = tuple(dict.fromkeys(seats))
        by_id = {s.id: s for s in all_seats}
        if any(i not in by_id or by_id[i].role == "gm" for i in readers):
            raise ValidationError("Give a clue to character seats.")
        heading = _optional_text(title, MAX_CLUE_TITLE_CHARS, "Clue title")
        body = _text(text) if text.strip() else (heading or label)
        vis = await self._private(game, *readers) if readers else await self.scene_visibility(game)
        return await self._append(
            game,
            "reveal",
            body,
            vis,
            author=gm.id,
            detail=EventDetail(knowledge_title=heading or None, shared=readers, doc=doc_id, image=image_id),
            key=client_key,
        )

    async def write_note(self, game_id: GameId, seat_id: SeatId, markdown: str) -> Seat:
        if len(markdown) > MAX_NOTE_CHARS:
            raise ValidationError(f"Notebook must be at most {MAX_NOTE_CHARS} characters.")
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

    async def write_director_brief(self, game_id: GameId, brief: str, *, through_seq: int) -> GameEvent | None:
        """Store the backstage Director's brief and notify the GM desk with a GM-only delta.

        Only the Director writes the brief. Its notification has no author so the front-stage Narrator receives it as
        new input on its next turn.
        """
        game = await self.game_service.game(game_id)
        channel = game.channel.model_copy(update={"director_seq": max(game.channel.director_seq, through_seq)})
        brief = brief.strip()
        if not brief or brief == game.director_brief:
            await self._save(game.model_copy(update={"channel": channel}))
            return None
        game = await self._save(game.model_copy(update={"director_brief": brief, "channel": channel}))
        return await self._append(
            game,
            "note",
            brief,
            await self._private(game),
            detail=EventDetail(mechanics={"document": "director_brief"}),
        )

    async def request_director(self, game_id: GameId, instruction: str, *, client_key: str | None = None) -> GameEvent:
        """Queue guidance for the backstage Director without blocking the table."""
        game = await self._active(game_id)
        gm = gm_seat(await self.seats.for_game(game.id))
        body = _text(instruction, MAX_DIRECTOR_INSTRUCTION_CHARS)
        return await self._append(
            game,
            "note",
            body,
            await self._private(game),
            author=gm.id,
            detail=EventDetail(mechanics={"director_request": body}),
            key=client_key,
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

    async def set_state(self, game_id: GameId, doc: str, key: str, value: JsonValue) -> GameEvent:
        """Write one runtime value: an attribute of the module document `doc` names.

        The value is validated against the rule's property schema; null clears the runtime override. A seat's
        document stays private to that seat and the GM, and every other document to the GM. A value set by hand at
        the GM desk has no author, so the Narrator's session reads it as new input on its next beat.
        """
        game = await self._active(game_id)
        snapshot = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        entity, key = await self._state_attribute(game, snapshot, doc, key, value)
        event, _ = await self._write_state(game, entity, key, value)
        return event

    async def _state_attribute(
        self, game: Game, snapshot: RuleSnapshot | None, doc: str, key: str, value: JsonValue
    ) -> tuple[Entity, str]:
        key = _text(key, MAX_STATE_KEY_CHARS)
        entity = await self._state_doc(game, doc)
        return entity, checked_attribute(snapshot, entity, key, value)

    async def _write_state(
        self, game: Game, entity: Entity, key: str, value: JsonValue, *, author: SeatId | None = None
    ) -> tuple[GameEvent, StateChange]:
        seats = await self.seats.for_game(game.id)
        holder = next((s for s in seats if s.entity_id == entity.id), None)
        frozen = entity.attributes.get(key)
        row = await self.game_state.get(game.id, entity.id, key)
        previous = row.value if row is not None else frozen
        if value is None:
            await self.game_state.delete(game.id, entity.id, key)
            value = frozen
        else:
            await self.game_state.put(
                StateItem(game_id=game.id, doc_key=entity.id, key=key, value=value, updated_at=self.clock.now())
            )
        vis = await self._private(game, holder.id) if holder is not None else await self._private(game)
        change = StateChange(
            key=key,
            value=value,
            previous=previous,
            seat_id=holder.id if holder else None,
            seat_name=holder.name if holder else "",
            doc_key=entity.id,
            doc_name=entity.name,
        )
        event = await self._append(
            game,
            "state",
            f"{entity.name}: {key} = {json.dumps(value, ensure_ascii=False)}",
            vis,
            author=author,
            detail=EventDetail(state=change, doc=entity.id),
        )
        return event, change

    async def _state_doc(self, game: Game, doc: str) -> Entity:
        """The module document that holds a runtime value.

        Runtime attributes overlay module documents only (rewrites of world documents included), so every stored
        value is one that calculate's docs, read_doc and the GM desk show. Bound rule and world documents stay
        read-only reference material.
        """
        if not doc.strip():
            raise ValidationError("Name the module document whose attribute holds this value.")
        _reject_asset_ref(doc, "doc")
        content = (await self.game_service.version(game)).content
        # A name the module shares with bound material means the module document here: only it can hold a value.
        chosen = Library(module_docs(game.module_version_id, content)).find(doc)
        if chosen is None:
            chosen, _ = await self.resolve_doc(game, doc)
        if chosen.layer != "module" or chosen.entity is None:
            raise ValidationError(
                f"{chosen.name} is bound rule or world material and stays read-only during play. Record runtime "
                "values on a module document."
            )
        return chosen.entity

    async def prepare_calculation(self, game_id: GameId, code: str, reason: str) -> tuple[CalcResult, int]:
        """Run a calculation over the live table, outside any write, and return it with the last state/roll sequence
        it read.

        The code reads module documents through docs and past rolls through rolls, and the result's edits are its
        set_doc calls, in order. Each edit names its document by ID, whichever reference the code named it by.
        """
        game = await self._active(game_id)
        clean_reason = _optional_text(reason, MAX_CALC_REASON_CHARS, "Calculation reason")
        events = await self.game_events.visible(game_id, None, kinds=_CALCULATION_INPUT_KINDS)
        rows = await self.game_state.for_game(game_id)
        content = (await self.game_service.version(game)).content
        refs = module_doc_refs(content)
        snapshot = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        rolls = [e.detail.roll for e in events if e.detail.roll]
        calc = await asyncio.to_thread(
            run_calculation,
            code,
            docs=calculation_docs(refs, rows),
            refs=refs,
            snapshot=snapshot,
            rolls=[roll.value for roll in rolls],
            roll_details=rolls,
            reason=clean_reason,
        )
        if calc.error:
            raise ValidationError(calc.error)
        edits = tuple(e.model_copy(update={"doc": refs[e.doc].id}) for e in calc.edits)
        return calc.model_copy(update={"edits": edits}), events[-1].seq if events else 0

    async def record_calculation(
        self, game_id: GameId, calc: CalcResult, *, expected_seq: int, client_key: str | None = None
    ) -> GameEvent:
        """Commit a prepared calculation unless state or rolls changed since it was prepared.

        Non-state events (OOC messages, whispers, Director notes, narration, etc.) never reject a calculation.
        Every edit is checked before any is written, so one invalid edit rejects them all. The edits are then written
        in the order the code made them, each with its own state event, and a GM-only calculation event records the
        code, the reason, the result and the committed edits. The GM authors all of them: the state changes are the
        calculation's own effects, unlike a value set by hand.
        """
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game_id, client_key)):
            return hit
        if await self.game_events.visible(
            game.id, None, after_seq=expected_seq, kinds=_CALCULATION_INPUT_KINDS, limit=1
        ):
            raise ValidationError("State changed during calculation. Read the latest values and calculate again.")
        snapshot = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        validated: list[tuple[Entity, str, JsonValue]] = []
        for edit in calc.edits:
            entity, key = await self._state_attribute(game, snapshot, edit.doc, edit.key, edit.value)
            validated.append((entity, key, edit.value))
        gm = gm_seat(await self.seats.for_game(game_id))
        committed: list[JsonValue] = []
        for entity, key, value in validated:
            _, change = await self._write_state(game, entity, key, value, author=gm.id)
            committed.append(_committed_edit(change, cleared=value is None))
        receipt: dict[str, JsonValue] = {
            "result": calc.result,
            "committed_edits": committed,
            "note": CALCULATION_RESULT_NOTE,
        }
        return await self._append(
            game,
            "calculation",
            json.dumps(receipt, ensure_ascii=False),
            await self._private(game),
            author=gm.id,
            detail=EventDetail(
                mechanics={
                    "code": calc.code,
                    "reason": calc.reason,
                    **receipt,
                }
            ),
            key=client_key,
        )

    async def record_entry_cue(
        self,
        game_id: GameId,
        seat_ids: Sequence[SeatId],
        text: str,
        *,
        client_key: str | None = None,
    ) -> GameEvent:
        """Record a one-shot audible or sensory cue visible only to the GM and seats just entering the scene."""
        game = await self._active(game_id)
        if client_key and (hit := await self.game_events.by_client_key(game.id, client_key)):
            return hit
        seats = await self.seats.for_game(game.id)
        gm = gm_seat(seats)
        characters = {s.id for s in seats if s.role != "gm"}
        if not seat_ids or set(seat_ids) - characters:
            raise ValidationError("Entry cue requires valid entering character seats.")
        vis = EventVisibility(kind="seats", seat_ids=tuple(dict.fromkeys((gm.id, *seat_ids))))
        return await self._append(
            game,
            "system",
            _text(text),
            vis,
            author=gm.id,
            detail=EventDetail(mechanics={"entry_cue": True}),
            key=client_key,
        )

    async def end(self, game_id: GameId, *, outcome: str = "", visibility: EventVisibility | None = None) -> Game:
        """End play and empty the floor queue. An outcome is published to the scene as the closing narration,
        so the story feed and the transcript show it; without one a system notice records the end."""
        game = await self._active(game_id)
        gm = gm_seat(await self.seats.for_game(game_id))
        vis = visibility if visibility is not None else await self.scene_visibility(game)
        if outcome.strip():
            await self._append(game, "narration", prose(outcome), vis, author=gm.id)
        else:
            await self._append(game, "system", "The game has ended.", vis, author=gm.id)
        channel = game.channel.model_copy(update={"unjudged_seq": 0, "paused_queue": (), "judge_reason": ""})
        return await self._save(game.model_copy(update={"status": "ended", "floor_queue": (), "channel": channel}))
