"""Prepare, play and persist a seat's incremental agent conversation.

Instructions are a frozen prefix that stays byte-identical for the whole game so providers can cache it; everything
that changes during play travels in the per-turn prompt. The World Interpreter's Narrator and Director instructions are
assembled from tagged blocks: their engine kernel, the frozen reference, the shared persona and, for the front stage,
the owner's preferences for the `gm` role. The Narrator's kernel closes with the rule mode its game's bound rules call
for. The Narrator's tool catalogue is frozen the same way: its only game-specific part, the document types search_docs
and list_docs offer, follows from the game's snapshots. An unseated figure the Narrator names in a speak handoff is
voiced by a single-turn fork of the Narrator's conversation: the same prefix with a short tail, discarded once its line
is published.

Each seat, including the Narrator's host seat, receives its current private notebook after the turn prompt. The loop
controls how long it retains this input. The seat's own notebook writes stay out of the stage events it receives.

Once a human player has written in another script than the adventure, the last thing a turn reads names the script of
the player's latest words and repeats them. The rule to follow the player's language stays in the frozen instructions,
but the adventure's own text, in the other language, lies between that rule and the turn.

Every role publishes only what it marks as public: the Narrator's narration blocks, a character's speech and action
blocks. A turn's public blocks come from every model response it completes, before, between and after its tool calls,
in the order the model wrote them; whatever else it writes stays in its own conversation.

The loop owns conversation history. Publication advances the seat's event cursor and calls the loop's optional
commit hook. The table can reuse a long-lived agent or open a fresh one with the same conversation key.
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Protocol

from fireside_docs.body_images import project_images_for_play
from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.repositories import TransactionScope

from fireside_agents.host import AgentHost
from fireside_agents.loop import Conversation, LoopAgent, TextPartKey
from fireside_models.ids import GameId, SeatId
from fireside_models.llm import CallContext, Purpose
from fireside_models.module import ModuleContent
from fireside_models.play import EventVisibility, Game, GameEvent, Seat, SeatTurnCursor, VoiceAction
from fireside_models.rule import RuleSnapshot
from fireside_play.config import PlayConfig
from fireside_play.drafts import DraftField, LiveDraft
from fireside_play.live import live_attributes, live_state_by_doc, state_overlay
from fireside_play.overlay import Library, module_docs
from fireside_play.prompts import (
    DEFAULT_GM_PERSONA,
    DIRECTOR_BASE,
    NARRATOR_BASE,
    SEAT_BASE,
    SEAT_POSTURES,
    VOICE_TASK,
)
from fireside_play.prompts.assembler import PromptAssembler, rule_attribute_keys, rule_mode
from fireside_play.public_output import CHARACTER, NARRATION, Block, TurnOutput, segments
from fireside_play.service.agent_tools import TurnTools
from fireside_play.service.games import gm_seat
from fireside_store.repos.games import SeatTurnCursorRepository

if TYPE_CHECKING:
    from fireside_play.service.games import GameService
    from fireside_play.service.rule_tools import RuleToolService
    from fireside_play.service.table import TableService


#: What ends a turn once a human player has written in another script than the adventure. Quoting the player's words
#: alone does not hold a model against pages in the adventure's language, so the reminder also names the script.
TABLE_LANGUAGE = "The player's language, in {script} script, unless they asked for another: {words}"
#: How many characters of the player's words the reminder repeats.
TABLE_LANGUAGE_CHARS = 120


class DraftSink(Protocol):
    """Receives the live draft of the turn in flight: whose it is, what it shows, its text and who may see it.

    A voice fork's draft also names the unseated figure the Narrator voices; every other draft leaves it out.
    """

    def __call__(
        self, seat_id: SeatId, field: DraftField, text: str, vis: EventVisibility, voice: VoiceAction | None = None, /
    ) -> None: ...


def gm_persona(game: Game) -> str:
    """The persona a game's World Interpreter speaks with, Narrator and Director alike: the one chosen when the game
    opened, else the default. Neither changes during play, so neither does any prefix that holds it."""
    return game.gm_persona or DEFAULT_GM_PERSONA


def event_message(event: GameEvent, names: dict[SeatId, str]) -> dict[str, object]:
    return {
        "seq": event.seq,
        "kind": event.kind,
        "visibility": event.visibility.kind,
        "author": names.get(event.author_seat_id, "Table") if event.author_seat_id else "Table",
        "recipients": [names[i] for i in event.visibility.seat_ids if i in names]
        if event.visibility.kind == "seats"
        else [],
        "text": event.text,
        **({"roll": event.detail.roll.model_dump()} if event.detail.roll else {}),
        **({"state": event.detail.state.model_dump()} if event.detail.state else {}),
        **({"clue": event.detail.knowledge_title} if event.detail.knowledge_title else {}),
        **({"mechanics": event.detail.mechanics} if event.detail.mechanics else {}),
        "voice": event.detail.voice,
    }


def _human_players(seats: Sequence[Seat]) -> set[SeatId]:
    return {s.id for s in seats if not s.is_ai and s.role != "gm"}


def _is_human_turn(event: GameEvent, humans: Collection[SeatId]) -> bool:
    """Whether a human player spoke or acted on the stage with this event."""
    return event.kind in ("speech", "action") and event.visibility.kind == "scene" and event.author_seat_id in humans


def _turn_events(events: Sequence[GameEvent], seats: Sequence[Seat]) -> list[dict[str, object]]:
    """Mark player language cues only in the stage input already visible to this actor."""
    names = {s.id: s.name for s in seats}
    humans = _human_players(seats)
    messages = []
    for event in events:
        message = event_message(event, names)
        if _is_human_turn(event, humans):
            message["human_turn"] = True
        messages.append(message)
    return messages


def _scripts(text: str) -> Counter[str]:
    """How much of a text each script holds, as Unicode names it (LATIN, CJK, CYRILLIC), in the UTF-8 length of its
    letters: one Chinese character says about as much as a few Latin letters."""
    weights: Counter[str] = Counter()
    for char in text:
        if char.isalpha():
            weights[unicodedata.name(char, "").partition(" ")[0]] += len(char.encode())
    return weights


def _shows_language(text: str, home: str) -> bool:
    """Whether a line tells which language its player writes. An exclamation in another script than the adventure's
    must not turn a whole table around, so it takes a phrase; a short line in the adventure's own turns it back."""
    weights = _scripts(text)
    return weights.total() >= 12 or weights[home] >= 6


def language_reminder(home: str, lines: Sequence[str]) -> str:
    """The reminder for the players' telling lines, oldest first, or nothing while each holds some of `home`, the
    script of the adventure.

    A Chinese line with English rule terms is no English line, and a player who asked for another language but goes on
    writing the adventure's needs no reminder: what they asked for is not what they write. From the first line in
    another script on, the latest line is always named. The conversation keeps every earlier reminder, so a player who
    returns to the adventure's language must be announced as well.
    """
    used = [_scripts(line) for line in lines]
    if not home or all(home in scripts for scripts in used):
        return ""
    script = home if home in used[-1] else used[-1].most_common(1)[0][0]
    return TABLE_LANGUAGE.format(script=script, words=" ".join(lines[-1].split())[:TABLE_LANGUAGE_CHARS])


def is_director_note(event: GameEvent) -> bool:
    """Director briefs and requests to the Director travel outside the front-stage event stream."""
    mechanics = event.detail.mechanics
    return event.kind == "note" and (mechanics.get("document") == "director_brief" or "director_request" in mechanics)


def is_director_brief(event: GameEvent) -> bool:
    """The host-only (`gm_only`) note that carries a brief the Director has just written."""
    return event.kind == "note" and event.detail.mechanics.get("document") == "director_brief"


def on_stage(event: GameEvent) -> bool:
    """Exclude private channels, Director notes and the replay-only audit of the Judge's ruling."""
    return (
        event.kind not in ("ooc", "whisper")
        and not is_director_note(event)
        and "floor_judgment" not in event.detail.mechanics
    )


def stage_events(events: Sequence[GameEvent]) -> list[GameEvent]:
    """Main-stage events for agents: side-channel whispers and table talk are not part of the stage."""
    return [e for e in events if on_stage(e)]


def stage_input(events: Sequence[GameEvent], seat_id: SeatId) -> list[GameEvent]:
    """The main-stage events a seat's turn reads: every stage event except the seat's own notebook writes.

    A notebook write is a note the seat authored, whether its AI wrote it or, for the host seat, a human at the GM desk.
    The notebook as it stands follows the turn's prompt as my_note instead, so no stale copy settles into the stored
    conversation.
    """
    return [e for e in stage_events(events) if not (e.kind == "note" and e.author_seat_id == seat_id)]


def scene_view(game: Game, seats: Sequence[Seat], content: ModuleContent) -> dict[str, object]:
    """The shared scene with the seated characters on and off it, as the host sees it."""
    place = content.play_entity(game.scene.place) if game.scene.place is not None else None

    def entry(s: Seat) -> dict[str, str]:
        return {"name": s.name, "role": s.role, "controller": s.occupant.kind}

    return {
        "title": game.scene.title,
        "time": game.scene.time,
        "place": place.name if place else None,
        "on_scene": [entry(s) for s in seats if s.role != "gm" and s.on_scene],
        "off_scene": [entry(s) for s in seats if s.role != "gm" and not s.on_scene],
    }


class TurnService(BaseService):
    agent_host: AgentHost
    transaction: TransactionScope
    seat_turn_cursors: SeatTurnCursorRepository
    game_service: GameService
    table_service: TableService
    rule_tool_service: RuleToolService
    config: PlayConfig

    async def _rules(self, game: Game) -> RuleSnapshot | None:
        """The rule snapshot a game binds, or None for a game that binds no rules."""
        return await self.rule_tool_service.snapshot(game.id) if game.rule_snapshot_id else None

    async def reference(
        self, game: Game, content: ModuleContent, seats: Sequence[Seat], *, front_stage: bool = True
    ) -> str:
        """The frozen adventure reference of the front-stage Narrator or, without the rules' own part, the backstage
        Director."""
        return await self._reference(game, content, seats, await self._rules(game), front_stage=front_stage)

    async def _reference(
        self,
        game: Game,
        content: ModuleContent,
        seats: Sequence[Seat],
        snapshot: RuleSnapshot | None,
        *,
        front_stage: bool,
    ) -> str:
        """The frozen reference of a game that binds these rules.

        It holds signal of a fixed size rather than the library itself: the adventure's title and premise, the seated
        cast in seat order with each card's ref, and how many documents of each type every bound scope holds, a scope
        the game does not bind left out. Documents are browsed with list_docs and read with read_doc. What the bound
        rules add is the front stage's, which adjudicates: their core rules, or, when they mark no core chapter, the
        attribute keys each of their document types defines. Everything here follows from the game's immutable
        snapshots and its seats, so the text is the same on every turn and the prompt prefix it opens stays cached.
        """
        # The path of a module document reads it whatever the other layers hold, so the module alone gives its ref.
        cards = Library(module_docs(game.module_version_id, content))
        by_id = {doc.doc_id: doc for doc in cards.docs}
        reference: dict[str, object] = {
            "adventure": content.title,
            "premise": project_images_for_play(content.seed),
            "seated_cast": [
                {
                    "name": seat.name,
                    "role": seat.role,
                    **({"ref": cards.exact_ref(by_id[seat.entity_id])} if seat.entity_id in by_id else {}),
                }
                for seat in seats
                if seat.role != "gm"
            ],
            "library_counts": await self.rule_tool_service.library_counts(content, snapshot),
        }
        if front_stage and snapshot is not None:
            if rule_mode(snapshot) == "core":
                reference["core_rules"] = project_images_for_play(snapshot.core_markdown)
            elif keys := rule_attribute_keys(snapshot):
                reference["rule_attribute_keys"] = keys
        return json.dumps(reference, ensure_ascii=False)

    async def narrator_instructions(
        self, game: Game, content: ModuleContent, seats: Sequence[Seat], *, preferences: str = ""
    ) -> str:
        """The front-stage Narrator's frozen instructions, the same for every beat and voice fork of the game.

        `NARRATOR_BASE` is the engine kernel, closed by the rule mode the game's bound rules call for; the frozen
        reference carries what that mode rules from; `preferences` are the owner's own instructions for the `gm` role,
        the weakest block. Both the mode and the reference follow from the same rule snapshot, read once, and no model
        is asked.
        """
        snapshot = await self._rules(game)
        return PromptAssembler(
            engine_kernel=NARRATOR_BASE,
            frozen_reference=await self._reference(game, content, seats, snapshot, front_stage=True),
            gm_persona=gm_persona(game),
            user_preferences=preferences,
            rule_mode=rule_mode(snapshot),
        ).assemble()

    async def director_instructions(self, game: Game, content: ModuleContent, seats: Sequence[Seat]) -> str:
        """The backstage Director's frozen instructions: `DIRECTOR_BASE`, the reference without the rules' own part and
        the persona it shares with the Narrator. The rule mode and the owner's preferences for the `gm` role are the
        Narrator's own."""
        return PromptAssembler(
            engine_kernel=DIRECTOR_BASE,
            frozen_reference=await self.reference(game, content, seats, front_stage=False),
            gm_persona=gm_persona(game),
        ).assemble()

    def _seat_instructions(self, seat: Seat, content: ModuleContent) -> str:
        """An AI seat's frozen prefix: the seat base, its role's posture, the adventure's public introduction and the
        seat's own card.

        Every seat shares the base. The posture follows the seat's role: a player character is a companion of the
        human players, a seated NPC an independent figure with its own aims. The introduction is the module version's
        title and its front page as every player reads it in the lobby (a version that predates front pages shows its
        old lobby text); an empty part is left out. Nothing host-only goes in: not the module premise, the module's
        other documents, the Director's brief or the bound rules. The version, the seat's role and the card frozen on
        the seat at opening never change, so the text stays byte-identical for the whole game.
        """
        adventure = {"title": content.title, "introduction": project_images_for_play(content.introduction)}
        character = {
            "name": seat.name,
            "role": seat.role,
            "summary": project_images_for_play(seat.summary),
            "body_markdown": project_images_for_play(seat.body_markdown),
        }
        sections = [SEAT_BASE, SEAT_POSTURES[seat.role]]
        if public := {key: text for key, text in adventure.items() if text.strip()}:
            sections.append(f"Public adventure introduction\n{json.dumps(public, ensure_ascii=False)}")
        sections.append(f"Character reference\n{json.dumps(character, ensure_ascii=False)}")
        return "\n\n".join(sections)

    async def _narrator_prompt(
        self,
        game: Game,
        host_seat: Seat,
        seats: Sequence[Seat],
        content: ModuleContent,
        fresh: Sequence[GameEvent],
        session: SeatTurnCursor | None,
        brief: GameEvent | None,
        language: Mapping[str, str],
    ) -> str:
        names = {s.id: s.name for s in seats}
        opening = session is None and not any(e.kind == "narration" for e in fresh)
        delta: dict[str, object] = {
            "beat": "Open the adventure." if opening else "Continue play.",
            "scene": scene_view(game, seats, content),
        }
        if game.channel.paused_queue:
            delta["paused_queue"] = [
                a.name if isinstance(a, VoiceAction) else names[a.seat_id]
                for a in game.channel.paused_queue
                if isinstance(a, VoiceAction) or a.seat_id in names
            ]
            delta["judge_reason"] = game.channel.judge_reason
        if brief is not None:
            delta["director_brief_update"] = project_images_for_play(brief.text)
        delta["events"] = _turn_events(stage_input(fresh, host_seat.id), seats)
        return json.dumps({**delta, **language}, ensure_ascii=False)

    async def _voice_prompt(
        self,
        game: Game,
        seats: Sequence[Seat],
        content: ModuleContent,
        voice: VoiceAction,
        fresh: Sequence[GameEvent],
        brief: GameEvent | None,
        language: Mapping[str, str],
    ) -> str:
        """The short tail of a voice fork: who speaks, the latest public stage and brief, its card, the task and the
        player's language."""
        delta: dict[str, object] = {"voice": voice.name, "scene": scene_view(game, seats, content)}
        if brief is not None:
            delta["director_brief_update"] = project_images_for_play(brief.text)
        delta["events"] = _turn_events(stage_events(fresh), seats)
        character = content.play_entity(voice.doc) if voice.doc is not None else None
        if character is not None:
            overlay = state_overlay(await self.table_service.game_state.for_game(game.id))
            delta["character"] = {
                "name": character.name,
                **({"aliases": list(character.aliases)} if character.aliases else {}),
                "summary": project_images_for_play(character.summary),
                "attributes": live_attributes(character, overlay),
                "body": project_images_for_play(character.body_markdown),
            }
        delta["task"] = VOICE_TASK
        return json.dumps({**delta, **language}, ensure_ascii=False)

    async def _fresh(
        self, game_id: GameId, seat_id: SeatId, session: SeatTurnCursor | None
    ) -> tuple[list[GameEvent], int]:
        """The events the seat's conversation has not received yet, and the input horizon they bring it to.

        Its last turn received everything up to the session's input_seq and committed its own events before its
        last_synced_seq. What other writers committed between the two, while that turn ran, is new, and so is every
        later event, the seat's own included: a Narrator's voiced lines and what an interrupted attempt at this turn
        already committed. The seat's own events from a turn it saved never come back to it.
        """
        if session is None:
            fresh = list(await self.table_service.game_events.visible(game_id, seat_id))
            return fresh, fresh[-1].seq if fresh else 0
        events = await self.table_service.game_events.visible(game_id, seat_id, after_seq=session.input_seq)
        fresh = [e for e in events if e.seq > session.last_synced_seq or e.author_seat_id != seat_id]
        return fresh, max(session.last_synced_seq, events[-1].seq if events else 0)

    async def _pending_brief(self, game_id: GameId, gm_id: SeatId, after_seq: int) -> GameEvent | None:
        """The latest Director brief the Narrator's conversation has not received; it supersedes any earlier one."""
        briefs = await self.table_service.game_events.visible(
            game_id, gm_id, after_seq=after_seq, kinds=("note",), where=is_director_brief, limit=1
        )
        return briefs[-1] if briefs else None

    async def _table_language(
        self, game_id: GameId, reader: SeatId, seats: Sequence[Seat], content: ModuleContent
    ) -> dict[str, str]:
        """`language_reminder` as the last field of a turn, for the lines of human players its reader saw. Empty while
        they all write the adventure's script, so such a table sends what it always did."""
        humans = _human_players(seats)
        home = next((script for script, _ in _scripts(f"{content.title} {content.introduction}").most_common(1)), "")
        spoken = await self.table_service.game_events.visible(
            game_id,
            reader,
            kinds=("speech", "action"),
            where=lambda e: _is_human_turn(e, humans) and _shows_language(e.text, home),
        )
        reminder = language_reminder(home, [e.text for e in spoken])
        return {"table_language": reminder} if reminder else {}

    async def _seat_prompt(
        self,
        game: Game,
        seat: Seat,
        seats: Sequence[Seat],
        content: ModuleContent,
        fresh: Sequence[GameEvent],
        language: Mapping[str, str],
    ) -> str:
        place = content.play_entity(game.scene.place) if game.scene.place is not None else None
        scene: dict[str, object] = (
            {
                "title": game.scene.title,
                "time": game.scene.time,
                "place": place.name if place else None,
                "on_scene": [
                    {"name": s.name, "role": s.role}
                    for s in seats
                    if s.role == "gm" or (s.on_scene and s.id != seat.id)
                ],
            }
            if seat.on_scene
            else {"you_are_away": True}
        )
        character = content.play_entity(seat.entity_id) if seat.entity_id else None
        overlay = state_overlay(await self.table_service.game_state.for_game(game.id))
        # Its own notebook writes are the only notes a seat sees, and they stay out of its stage input.
        return json.dumps(
            {
                "scene": scene,
                "my_live_attributes": live_attributes(character, overlay) if character else overlay.get(seat.id, {}),
                "events": _turn_events(stage_input(fresh, seat.id), seats),
                **language,
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _my_note(seat: Seat, live_state: dict[str, object] | None, language: Mapping[str, str]) -> str:
        """The seat's notebook (and, for the Narrator, changed runtime live_state) sent after its turn's prompt.

        An AI seat's turn and a Narrator beat send it alike, whoever wrote the notebook last: the seat's AI or, for
        the host seat, a human at the GM desk. It goes with this turn's requests only, behind a cache point. The
        stored session keeps the turn's prompt without it, so every turn reads one fresh copy and the next turn's
        cached prefix still reaches the end of this prompt. A voice fork sends none: it repeats the Narrator's stored
        conversation and adds only its own tail. The language reminder closes this text when there is any, and the
        prompt otherwise: it never opens an ephemeral part of its own, which would end the cached prefix earlier.
        """
        payload: dict[str, object] = {}
        if seat.note.strip():
            payload["my_note"] = project_images_for_play(seat.note)
        if live_state:
            payload["live_state"] = live_state
        return json.dumps({**payload, **language}, ensure_ascii=False) if payload else ""

    async def run(
        self, game_id: GameId, seat_id: SeatId, *, on_draft: DraftSink | None = None, agent: LoopAgent | None = None
    ) -> None:
        """Play the AI seat's turn and publish its events.

        The turn runs on `agent`, the seat's long-lived agent, when one is given.
        """
        game = await self.game_service.game(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        if not seat.is_ai:
            raise ValidationError("The seat has a human controller.")
        is_narrator = seat.role == "gm"
        seats = await self.table_service.seats.for_game(game_id)
        session = await self.seat_turn_cursors.get(seat_id)
        cursor = session.last_synced_seq if session else 0
        briefed = session.brief_seq if session else 0
        content = (await self.game_service.version(game)).content
        visibility = await self.table_service.scene_visibility(game)
        tools = TurnTools(
            game,
            seat,
            content,
            self.table_service,
            self.rule_tool_service,
            self.transaction,
            cursor,
            visibility,
            await self.table_service.game_events.last_seq(game_id),
            # Only the Narrator's catalogue searches the frozen material by document type.
            doc_types=await self.rule_tool_service.doc_type_keys(game, content) if is_narrator else (),
        )
        ctx = CallContext(game_id=game_id, seat_id=seat_id, model_override=seat.model_id)
        instance = await self.agent_host.instance(
            seat.role, (Purpose.gm_turn if is_narrator else Purpose.seat_turn).value
        )
        # The `gm` role template prompt is placed as the instructions' preferences block rather than appended.
        instructions = (
            await self.narrator_instructions(game, content, seats, preferences=instance.template.system_prompt)
            if is_narrator
            else self._seat_instructions(seat, content)
        )
        fresh, horizon = await self._fresh(game_id, seat.id, session)
        brief = await self._pending_brief(game_id, seat.id, briefed) if is_narrator else None
        narrator_live_state: dict[str, object] | None = None
        if is_narrator:
            rows = await self.table_service.game_state.for_game(game_id)
            narrator_live_state = dict(live_state_by_doc(content, seats, rows)) or None
        language = await self._table_language(game_id, seat.id, seats, content)
        my_note = self._my_note(seat, narrator_live_state, language)
        last = {} if my_note else language
        prompt = (
            await self._narrator_prompt(game, seat, seats, content, fresh, session, brief, last)
            if is_narrator
            else await self._seat_prompt(game, seat, seats, content, fresh, last)
        )
        # A seat's draft reaches exactly the audience its events will: the scene while it is present, otherwise only
        # the host seat and itself. The Narrator's narration follows the scene as its tools change it.
        seat_audience = (
            visibility
            if is_narrator or seat.on_scene
            else EventVisibility(kind="seats", seat_ids=tuple(dict.fromkeys((gm_seat(seats).id, seat.id))))
        )
        output = TurnOutput(NARRATION if is_narrator else CHARACTER)
        draft = LiveDraft(output.kinds)

        def stream(part: TextPartKey, text: str) -> None:
            if on_draft is not None and (current := draft.update(part, text)) is not None:
                on_draft(seat_id, current.field, current.text, tools.visibility if is_narrator else seat_audience)

        async def check_beat() -> str | None:
            return await tools.check_beat(narrated=bool(output.blocks))

        result = await instance.run(
            prompt=prompt,
            instructions=instructions,
            output_type=str,
            ctx=ctx,
            tools=tools.catalogue(),
            max_tool_calls=self.config.max_tool_calls,
            completion_check=check_beat if is_narrator else None,
            on_text=stream if on_draft is not None else None,
            on_response=output.add,
            append_template_prompt=not is_narrator,
            ephemeral_prompt=my_note,
            refresh_on_compaction=("director_brief_update", project_images_for_play(game.director_brief))
            if is_narrator
            else None,
            agent=agent if agent is not None else instance.loop.agent(Conversation(key=seat.id)),
        )
        async with tools.write():
            await self._publish(tools, output.blocks)
            # The horizon moves past everything committed so far, this turn's own events included, so the next turn
            # neither reads them again nor shares this turn's tool keys. Stage input another writer committed while
            # this turn ran stays new past input_seq; a Director brief written meanwhile waits on the brief watermark.
            await self.seat_turn_cursors.put(
                SeatTurnCursor(
                    seat_id=seat.id,
                    last_synced_seq=await self.table_service.game_events.last_seq(game_id),
                    input_seq=horizon,
                    brief_seq=brief.seq if brief else briefed,
                )
            )
            if result.commit is not None:
                await result.commit()

    async def voice(
        self, game_id: GameId, *, on_draft: DraftSink | None = None, agent: LoopAgent | None = None
    ) -> None:
        """Voice the unseated figure at the head of the floor queue in a single-turn fork of the Narrator's session.

        The fork sends the Narrator's frozen instructions, its tool catalogue and its stored history unchanged, so the
        provider's cached prefix serves it under the Narrator's own cache key, and adds a short tail scoped to this
        figure: the stage events since the Narrator's horizon, any Director brief its conversation has not received,
        the figure's character card when it has one, and the task. The tools stay advertised but cannot run. Its
        speech and action blocks are read like an AI seat's and published as host-authored speech and action, labelled
        with the figure, and the fork is then discarded: the Narrator's session, its event horizon and its brief
        watermark stay as they were, so the Narrator's next beat reads the figure's line as an ordinary stage event.
        The fork runs on `agent`, the Narrator's long-lived agent, when one is given.
        """
        game = await self.game_service.game(game_id)
        voice = game.floor_head
        if not isinstance(voice, VoiceAction):
            raise ValidationError("No unseated figure holds the floor.")
        seats = await self.table_service.seats.for_game(game_id)
        gm = gm_seat(seats)
        if not gm.is_ai:
            raise ValidationError("The GM seat has a human controller.")
        session = await self.seat_turn_cursors.get(gm.id)
        cursor = session.last_synced_seq if session else 0
        content = (await self.game_service.version(game)).content
        visibility = await self.table_service.scene_visibility(game)
        start_seq = await self.table_service.game_events.last_seq(game_id)
        tools = TurnTools(
            game,
            gm,
            content,
            self.table_service,
            self.rule_tool_service,
            self.transaction,
            cursor,
            visibility,
            start_seq,
            doc_types=await self.rule_tool_service.doc_type_keys(game, content),
        )
        ctx = CallContext(game_id=game_id, seat_id=gm.id, model_override=gm.model_id)
        instance = await self.agent_host.instance(gm.role, Purpose.gm_voice.value)
        instructions = await self.narrator_instructions(
            game, content, seats, preferences=instance.template.system_prompt
        )
        fresh, _ = await self._fresh(game_id, gm.id, session)
        brief = await self._pending_brief(game_id, gm.id, session.brief_seq if session else 0)
        language = await self._table_language(game_id, gm.id, seats, content)
        prompt = await self._voice_prompt(game, seats, content, voice, fresh, brief, language)
        output = TurnOutput(CHARACTER)
        draft = LiveDraft(output.kinds)

        def stream(part: TextPartKey, text: str) -> None:
            if on_draft is not None and (current := draft.update(part, text)) is not None:
                on_draft(gm.id, current.field, current.text, visibility, voice)

        await instance.run(
            prompt=prompt,
            instructions=instructions,
            output_type=str,
            ctx=ctx,
            tools=tools.catalogue(),
            max_tool_calls=0,
            tool_choice="none",
            on_text=stream if on_draft is not None else None,
            on_response=output.add,
            append_template_prompt=False,
            ephemeral=True,
            agent=agent if agent is not None else instance.loop.agent(Conversation(key=gm.id)),
        )
        # The fork's transcript and reasoning are dropped here: only the figure's published line remains.
        async with tools.write():
            current = await self.game_service.game(game_id)
            if current.status != "active":
                return
            if current.floor_head != voice:
                raise DomainError(ErrorCode.E_INTERRUPTED, "The floor moved on while the Narrator voiced this figure.")
            await self.table_service.post_voice(
                game_id, voice, segments(output.blocks), client_key=f"voice:{gm.id}:{start_seq}"
            )

    async def _publish(self, tools: TurnTools, blocks: Sequence[Block]) -> None:
        """Publish the turn's public blocks. A Narrator beat's handoff takes effect in the same write, after narration.

        A Narrator beat's narration blocks become one narration event, a blank line apart, so the reader takes them
        beat by beat in the order they were written. An AI seat's blocks become its speech and action events in the
        order it wrote them; a turn with nothing to publish keeps the character silent, as a human's pass does, so the
        scene still sees the turn. A seat whose floor moved on while it wrote, as when a human GM asked for a roll
        first, publishes nothing: the turn is superseded like a voice fork's.

        The text is published in the write that saves the turn's session, so a retry never finds it and it carries no
        idempotency key: a key could only ever match an earlier turn's events and swallow this one's.
        """
        game_id, seat_id = tools.game.id, tools.seat.id
        game = await self.game_service.game(game_id)
        if game.status != "active":
            return
        if tools.seat.role == "gm":
            narration = "\n\n".join(text for _, text in blocks)
            if not narration:
                raise ValidationError("The Narrator's beat wrote no <narration> block, so it has nothing to publish.")
            handoff = tools.handoff_plan
            closing_vis: EventVisibility | None = None
            if handoff is not None and handoff.kind == "end":
                # Keep seats that were on scene at the start of the closing beat in the ending audience even if
                # remove_members ran earlier in the same beat, without widening to seats already absent before it.
                current_vis = await self.table_service.scene_visibility(game)
                closing_vis = EventVisibility(
                    kind="scene",
                    seat_ids=tuple(dict.fromkeys((*tools.start_visibility.seat_ids, *current_vis.seat_ids))),
                )
            await self.table_service.narrate(game_id, narration, visibility=closing_vis)
            if handoff is None:
                return
            if handoff.kind == "speak":
                await self.table_service.queue_speakers(game_id, handoff.speakers)
            elif handoff.kind == "roll":
                await self.table_service.request_rolls(game_id, handoff.rolls)
            else:
                # The closing narration is already on the scene; the outcome follows it and the game closes.
                await self.table_service.end(game_id, outcome=handoff.outcome, visibility=closing_vis)
        else:
            if game.floor_head != tools.game.floor_head:
                raise DomainError(ErrorCode.E_INTERRUPTED, "The floor moved on while this seat wrote its turn.")
            if line := segments(blocks):
                await self.table_service.post_segments(game_id, seat_id, line)
            else:
                await self.table_service.pass_turn(game_id, seat_id)


__all__ = ["TurnService", "event_message", "gm_persona", "scene_view", "stage_events"]
