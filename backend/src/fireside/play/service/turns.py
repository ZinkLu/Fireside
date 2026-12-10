"""Prepare, play and persist a seat's incremental agent conversation.

Instructions are a frozen prefix that stays byte-identical for the whole game so providers can cache it; everything
that changes during play travels in the per-turn prompt. The GM's and the Director's instructions are assembled from
tagged blocks: their engine kernel, the frozen reference, the GM persona and, for the front stage, the owner's
preferences for the GM role. The front stage's kernel closes with the rule mode its game's bound rules call for. The
GM's tool catalogue is frozen the same way: its only game-specific part, the document types search_docs and list_docs
offer, follows from the game's snapshots. An unseated figure the AI GM names in a speak handoff is voiced by a
single-turn fork of the GM's conversation: the same prefix with a short tail, discarded once its line is published.

A seat's private notebook, the GM's included, reaches each of its turns as it stands, after the turn's prompt and in
that turn's requests only. The seat's own notebook writes are no stage events for it, so no stale copy of the notebook
settles into its stored conversation.

Every role publishes only what it marks as public: the GM's narration blocks, a character's speech and action blocks.
A turn's public blocks come from every model response it completes, before, between and after its tool calls, in the
order the model wrote them; whatever else it writes stays in its own conversation.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol

from fireside_docs.body_images import project_images_for_play
from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.repositories import TransactionScope

from fireside.agents.compaction import CompactedSession, splice_session
from fireside.agents.host import AgentHost
from fireside.agents.loop import TextPartKey
from fireside.models.ids import GameId, SeatId
from fireside.models.llm import CallContext, Purpose
from fireside.models.module import ModuleContent
from fireside.models.play import EventVisibility, Game, GameEvent, Seat, SeatAgentSession, VoiceAction
from fireside.models.rule import RuleSnapshot
from fireside.play.config import PlayConfig
from fireside.play.drafts import DraftField, LiveDraft
from fireside.play.live import live_attributes, state_overlay
from fireside.play.overlay import Library, module_docs
from fireside.play.prompts import (
    DEFAULT_GM_PERSONA,
    DIRECTOR_BASE,
    GM_BASE,
    GM_COMPACTION_FOCUS,
    SEAT_BASE,
    SEAT_COMPACTION_FOCUS,
    SEAT_POSTURES,
    VOICE_TASK,
)
from fireside.play.prompts.assembler import PromptAssembler, rule_attribute_keys, rule_mode
from fireside.play.public_output import CHARACTER, NARRATION, Block, TurnOutput, segments
from fireside.play.service.agent_tools import TurnTools, private_records
from fireside.play.service.games import gm_seat
from fireside.store.repos.games import SeatAgentSessionRepository

if TYPE_CHECKING:
    from fireside.play.service.games import GameService
    from fireside.play.service.rule_tools import RuleToolService
    from fireside.play.service.table import TableService


class DraftSink(Protocol):
    """Receives the live draft of the turn in flight: whose it is, what it shows, its text and who may see it.

    A voice fork's draft also names the unseated figure the GM voices; every other draft leaves it out.
    """

    def __call__(
        self, seat_id: SeatId, field: DraftField, text: str, vis: EventVisibility, voice: VoiceAction | None = None, /
    ) -> None: ...


def gm_persona(game: Game) -> str:
    """The persona a game's GM speaks with, the front stage and the Director alike: the one chosen when the game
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


def is_director_note(event: GameEvent) -> bool:
    """Director briefs and requests to the Director travel outside the front-stage event stream."""
    mechanics = event.detail.mechanics
    return event.kind == "note" and (mechanics.get("document") == "director_brief" or "director_request" in mechanics)


def is_director_brief(event: GameEvent) -> bool:
    """The GM-only note that carries a brief the Director has just written."""
    return event.kind == "note" and event.detail.mechanics.get("document") == "director_brief"


def on_stage(event: GameEvent) -> bool:
    """Whether agents receive the event as main-stage input: whispers, table talk and Director notes are not."""
    return event.kind not in ("ooc", "whisper") and not is_director_note(event)


def stage_events(events: Sequence[GameEvent]) -> list[GameEvent]:
    """Main-stage events for agents: side-channel whispers and table talk are not part of the stage."""
    return [e for e in events if on_stage(e)]


def stage_input(events: Sequence[GameEvent], seat_id: SeatId) -> list[GameEvent]:
    """The main-stage events a seat's turn reads: every stage event except the seat's own notebook writes.

    A notebook write is a note the seat authored, whether its AI wrote it or, for the GM, a human at the GM desk. The
    notebook as it stands follows the turn's prompt as my_note instead, so no stale copy settles into the stored
    conversation.
    """
    return [e for e in stage_events(events) if not (e.kind == "note" and e.author_seat_id == seat_id)]


def compaction_focus(seat: Seat) -> str:
    """What a summary of the seat's conversation keeps: the GM's record of the game or a character's own memory.

    Both the in-run overflow guard of its turns and its background compaction summarize with it.
    """
    return GM_COMPACTION_FOCUS if seat.role == "gm" else SEAT_COMPACTION_FOCUS


def scene_view(game: Game, seats: Sequence[Seat], content: ModuleContent) -> dict[str, object]:
    """The shared scene with the seated characters on and off it, as the GM sees it."""
    place = content.entity(game.scene.place) if game.scene.place is not None else None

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
    seat_agent_sessions: SeatAgentSessionRepository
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
        """The frozen adventure reference of the front-stage GM or, without the rules' own part, the backstage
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

    async def gm_instructions(
        self, game: Game, content: ModuleContent, seats: Sequence[Seat], *, preferences: str = ""
    ) -> str:
        """The front-stage GM's frozen instructions, the same for every beat and voice fork of the game.

        M1-GM is the engine kernel, closed by the rule mode the game's bound rules call for; the frozen reference
        carries what that mode rules from; `preferences` are the owner's own instructions for the GM role, the weakest
        block. Both the mode and the reference follow from the same rule snapshot, read once, and no model is asked.
        """
        snapshot = await self._rules(game)
        return PromptAssembler(
            engine_kernel=GM_BASE,
            frozen_reference=await self._reference(game, content, seats, snapshot, front_stage=True),
            gm_persona=gm_persona(game),
            user_preferences=preferences,
            rule_mode=rule_mode(snapshot),
        ).assemble()

    async def director_instructions(self, game: Game, content: ModuleContent, seats: Sequence[Seat]) -> str:
        """The backstage Director's frozen instructions: M1-Director, the reference without the rules' own part and
        the GM persona it shares with the front stage. The rule mode and the owner's preferences for the GM role are
        the front stage's own."""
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
        old lobby text); an empty part is left out. Nothing GM-only goes in: not the GM premise, the module's other
        documents, the Director's brief or the bound rules. The version, the seat's role and the card frozen on the
        seat at opening never change, so the text stays byte-identical for the whole game.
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

    async def _gm_prompt(
        self,
        game: Game,
        gm: Seat,
        seats: Sequence[Seat],
        content: ModuleContent,
        fresh: Sequence[GameEvent],
        session: SeatAgentSession | None,
        brief: GameEvent | None,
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
        delta["events"] = [event_message(e, names) for e in stage_input(fresh, gm.id)]
        return json.dumps(delta, ensure_ascii=False)

    async def _voice_prompt(
        self,
        game: Game,
        seats: Sequence[Seat],
        content: ModuleContent,
        voice: VoiceAction,
        fresh: Sequence[GameEvent],
        brief: GameEvent | None,
    ) -> str:
        """The short tail of a voice fork: who speaks, the latest public stage and brief, its card and the task."""
        names = {s.id: s.name for s in seats}
        delta: dict[str, object] = {"voice": voice.name, "scene": scene_view(game, seats, content)}
        if brief is not None:
            delta["director_brief_update"] = project_images_for_play(brief.text)
        delta["events"] = [event_message(e, names) for e in stage_events(fresh)]
        character = content.entity(voice.doc) if voice.doc is not None else None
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
        return json.dumps(delta, ensure_ascii=False)

    async def _fresh(
        self, game_id: GameId, seat_id: SeatId, session: SeatAgentSession | None
    ) -> tuple[list[GameEvent], int]:
        """The events the seat's conversation has not received yet, and the input horizon they bring it to.

        Its last turn received everything up to the session's input_seq and committed its own events before its
        last_synced_seq. What other writers committed between the two, while that turn ran, is new, and so is every
        later event, the seat's own included: a GM's voiced lines and what an interrupted attempt at this turn already
        committed. The seat's own events from a turn it saved never come back to it.
        """
        if session is None:
            fresh = list(await self.table_service.game_events.visible(game_id, seat_id))
            return fresh, fresh[-1].seq if fresh else 0
        events = await self.table_service.game_events.visible(game_id, seat_id, after_seq=session.input_seq)
        fresh = [e for e in events if e.seq > session.last_synced_seq or e.author_seat_id != seat_id]
        return fresh, max(session.last_synced_seq, events[-1].seq if events else 0)

    async def _pending_brief(self, game_id: GameId, gm_id: SeatId, after_seq: int) -> GameEvent | None:
        """The latest Director brief the GM's conversation has not received; it supersedes any earlier one."""
        briefs = await self.table_service.game_events.visible(
            game_id, gm_id, after_seq=after_seq, kinds=("note",), where=is_director_brief, limit=1
        )
        return briefs[-1] if briefs else None

    async def _seat_prompt(
        self, game: Game, seat: Seat, seats: Sequence[Seat], content: ModuleContent, fresh: Sequence[GameEvent]
    ) -> str:
        names = {s.id: s.name for s in seats}
        place = content.entity(game.scene.place) if game.scene.place is not None else None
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
        character = content.entity(seat.entity_id) if seat.entity_id else None
        overlay = state_overlay(await self.table_service.game_state.for_game(game.id))
        # Its own notebook writes are the only notes a seat sees, and they stay out of its stage input.
        return json.dumps(
            {
                "scene": scene,
                "my_live_attributes": live_attributes(character, overlay) if character else overlay.get(seat.id, {}),
                "events": [event_message(e, names) for e in stage_input(fresh, seat.id)],
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _my_note(seat: Seat) -> str:
        """The seat's notebook as it stands, sent after its turn's prompt; nothing when the notebook is empty.

        An AI seat's turn and the front-stage GM's beat send it alike, whoever wrote the notebook last: the seat's AI
        or, for the GM, a human at the GM desk. It goes with this turn's requests only. The stored session keeps the
        turn's prompt without it, so every turn reads one notebook, the latest, and the next turn's cached prefix still
        reaches the end of this prompt. A voice fork sends none: it repeats the GM's stored conversation and adds only
        its own tail.
        """
        if not seat.note.strip():
            return ""
        return json.dumps({"my_note": project_images_for_play(seat.note)}, ensure_ascii=False)

    async def run(self, game_id: GameId, seat_id: SeatId, *, on_draft: DraftSink | None = None) -> None:
        game = await self.game_service.game(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        if not seat.is_ai:
            raise ValidationError("The seat has a human controller.")
        gm = seat.role == "gm"
        seats = await self.table_service.seats.for_game(game_id)
        session = await self.seat_agent_sessions.get(seat_id)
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
            # Only the GM's catalogue searches the frozen material by document type.
            doc_types=await self.rule_tool_service.doc_type_keys(game, content) if gm else (),
        )
        ctx = CallContext(game_id=game_id, seat_id=seat_id, model_override=seat.model_id)
        instance = await self.agent_host.instance(seat.role, (Purpose.gm_turn if gm else Purpose.seat_turn).value)
        # The GM role's template prompt is placed as the instructions' preferences block rather than appended.
        instructions = (
            await self.gm_instructions(game, content, seats, preferences=instance.template.system_prompt)
            if gm
            else self._seat_instructions(seat, content)
        )
        fresh, horizon = await self._fresh(game_id, seat.id, session)
        brief = await self._pending_brief(game_id, seat.id, briefed) if gm else None
        prompt = (
            await self._gm_prompt(game, seat, seats, content, fresh, session, brief)
            if gm
            else await self._seat_prompt(game, seat, seats, content, fresh)
        )
        model = self.agent_host.context_model(instance.template, instance.purpose, ctx)
        # A seat's draft reaches exactly the audience its events will: the scene while it is present, otherwise only
        # the GM and itself. The GM's narration follows the scene as its tools change it.
        seat_audience = (
            visibility
            if gm or seat.on_scene
            else EventVisibility(kind="seats", seat_ids=tuple(dict.fromkeys((gm_seat(seats).id, seat.id))))
        )
        output = TurnOutput(NARRATION if gm else CHARACTER)
        draft = LiveDraft(output.kinds)

        def stream(part: TextPartKey, text: str) -> None:
            if on_draft is not None and (current := draft.update(part, text)) is not None:
                on_draft(seat_id, current.field, current.text, tools.visibility if gm else seat_audience)

        async def check_beat() -> str | None:
            return await tools.check_beat(narrated=bool(output.blocks))

        result = await instance.run(
            prompt=prompt,
            instructions=instructions,
            output_type=str,
            ctx=ctx,
            tools=tools.catalogue(),
            max_tool_calls=self.config.max_tool_calls,
            history_json=session.messages_json if session else None,
            previous_model=session.model_id if session else None,
            private_records=lambda: self.private_records(seat),
            completion_check=check_beat if gm else None,
            on_text=stream if on_draft is not None else None,
            on_response=output.add,
            compaction_focus=compaction_focus(seat),
            append_template_prompt=not gm,
            ephemeral_prompt=self._my_note(seat),
        )
        if not result.session_json:
            raise RuntimeError("The agent harness did not return a durable message history.")
        async with tools.write():
            await self._publish(tools, output.blocks)
            # The horizon moves past everything committed so far, this turn's own events included, so the next turn
            # neither reads them again nor shares this turn's tool keys. Stage input another writer committed while
            # this turn ran stays new past input_seq; a Director brief written meanwhile waits on the brief watermark.
            await self.seat_agent_sessions.put(
                SeatAgentSession(
                    seat_id=seat.id,
                    model_id=model.id,
                    last_synced_seq=await self.table_service.game_events.last_seq(game_id),
                    input_seq=horizon,
                    messages_json=result.session_json,
                    brief_seq=brief.seq if brief else briefed,
                )
            )

    async def voice(self, game_id: GameId, *, on_draft: DraftSink | None = None) -> None:
        """Voice the unseated figure at the head of the floor queue in a single-turn fork of the AI GM's session.

        The fork sends the GM's frozen instructions, its tool catalogue and its stored history unchanged, so the
        provider's cached prefix serves it under the GM's own cache key, and adds a short tail scoped to this figure:
        the stage events since the GM's horizon, any Director brief its conversation has not received, the figure's
        character card when it has one, and the task. The tools stay advertised but cannot run. Its speech and action
        blocks are read like an AI seat's and published as the GM's speech and action, labelled with the figure, and
        the fork is then discarded: the GM's session, its event horizon and its brief watermark stay as they were, so
        the GM's next beat reads the figure's line as an ordinary stage event.
        """
        game = await self.game_service.game(game_id)
        voice = game.floor_head
        if not isinstance(voice, VoiceAction):
            raise ValidationError("No unseated figure holds the floor.")
        seats = await self.table_service.seats.for_game(game_id)
        gm = gm_seat(seats)
        if not gm.is_ai:
            raise ValidationError("The GM seat has a human controller.")
        session = await self.seat_agent_sessions.get(gm.id)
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
        instructions = await self.gm_instructions(game, content, seats, preferences=instance.template.system_prompt)
        fresh, _ = await self._fresh(game_id, gm.id, session)
        brief = await self._pending_brief(game_id, gm.id, session.brief_seq if session else 0)
        prompt = await self._voice_prompt(game, seats, content, voice, fresh, brief)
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
            history_json=session.messages_json if session else None,
            previous_model=session.model_id if session else None,
            on_text=stream if on_draft is not None else None,
            on_response=output.add,
            append_template_prompt=False,
        )
        # The fork's transcript and reasoning are dropped here: only the figure's published line remains.
        async with tools.write():
            current = await self.game_service.game(game_id)
            if current.status != "active":
                return
            if current.floor_head != voice:
                raise DomainError(ErrorCode.E_INTERRUPTED, "The floor moved on while the GM voiced this figure.")
            await self.table_service.post_voice(
                game_id, voice, segments(output.blocks), client_key=f"voice:{gm.id}:{start_seq}"
            )

    async def private_records(self, seat: Seat) -> str:
        """The seat's exact durable records, merged into a compaction summary."""
        records = await private_records(self.table_service, seat.game_id, seat.id)
        return json.dumps(records, ensure_ascii=False) if records else ""

    async def _publish(self, tools: TurnTools, blocks: Sequence[Block]) -> None:
        """Publish the turn's public blocks. A GM beat's handoff takes effect in the same write, after its narration.

        A GM beat's narration blocks become one narration event, a blank line apart, so the reader takes them beat by
        beat in the order they were written. An AI seat's blocks become its speech and action events in the order it
        wrote them; a turn with nothing to publish keeps the character silent, as a human's pass does, so the scene
        still sees the turn. A seat whose floor moved on while it wrote, as when a human GM asked for a roll first,
        publishes nothing: the turn is superseded like a voice fork's.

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
                raise ValidationError("The GM's beat wrote no <narration> block, so it has nothing to publish.")
            await self.table_service.narrate(game_id, narration)
            handoff = tools.handoff_plan
            if handoff is None:
                return
            if handoff.kind == "speak":
                await self.table_service.queue_speakers(game_id, handoff.speakers)
            elif handoff.kind == "roll":
                await self.table_service.request_rolls(game_id, handoff.rolls)
            else:
                # The closing narration is already on the scene; the outcome follows it and the game closes.
                await self.table_service.end(game_id, outcome=handoff.outcome)
        else:
            if game.floor_head != tools.game.floor_head:
                raise DomainError(ErrorCode.E_INTERRUPTED, "The floor moved on while this seat wrote its turn.")
            if line := segments(blocks):
                await self.table_service.post_segments(game_id, seat_id, line)
            else:
                await self.table_service.pass_turn(game_id, seat_id)

    # ---------------------------------------------------------------- background compaction

    async def _purpose(self, seat: Seat) -> str:
        return (Purpose.gm_turn if seat.role == "gm" else Purpose.seat_turn).value

    async def compaction_due(self, game_id: GameId, seat_id: SeatId) -> bool:
        seat = await self.game_service.seat(game_id, seat_id)
        session = await self.seat_agent_sessions.get(seat_id)
        if session is None or not seat.is_ai:
            return False
        instance = await self.agent_host.instance(seat.role, await self._purpose(seat))
        ctx = CallContext(game_id=game_id, seat_id=seat_id, model_override=seat.model_id)
        model = self.agent_host.context_model(instance.template, instance.purpose, ctx)
        if model.id != session.model_id:
            return False
        return instance.compaction_due(session.messages_json, context_window=model.context_window)

    async def compact(self, game_id: GameId, seat_id: SeatId) -> bool:
        """Summarize a snapshot of the seat's session and splice it in, keeping turns committed meanwhile.

        The summary keeps what the seat's role focus names. It is metered and traced as `compact`, apart from the
        turns, and runs on the model the seat's turns use: the seat's own model, else its role template's, else the
        default slot that turns share.
        """
        seat = await self.game_service.seat(game_id, seat_id)
        snapshot = await self.seat_agent_sessions.get(seat_id)
        if snapshot is None:
            return False
        instance = await self.agent_host.instance(seat.role, Purpose.compact.value)
        ctx = CallContext(game_id=game_id, seat_id=seat_id, model_override=seat.model_id)
        run = await instance.compact(
            session_json=snapshot.messages_json,
            ctx=ctx,
            private_records=lambda: self.private_records(seat),
            compaction_focus=compaction_focus(seat),
        )
        applied = False
        try:
            summary = CompactedSession(snapshot_json=snapshot.messages_json, messages_json=run.messages_json)
            if summary.shrinks:
                async with self.transaction():
                    current = await self.seat_agent_sessions.get(seat_id)
                    if current is not None and current.model_id == snapshot.model_id:
                        spliced = splice_session(summary, current.messages_json)
                        if spliced is not None:
                            await self.seat_agent_sessions.put(current.model_copy(update={"messages_json": spliced}))
                            applied = True
        finally:
            await instance.record_compaction(run, applied=applied)
        return applied


__all__ = ["TurnService", "event_message", "gm_persona", "scene_view", "stage_events"]
