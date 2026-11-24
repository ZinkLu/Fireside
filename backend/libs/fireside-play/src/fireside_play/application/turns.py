"""Prepare, play and persist a seat's incremental agent conversation."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from typing import TYPE_CHECKING

from fireside_agents import AgentHost
from fireside_ioc import BaseService
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import GameId, SeatId
from fireside_kernel.repositories import TransactionScope
from fireside_llm import CallContext, Purpose
from fireside_world.domain.modules import ModuleContent

from fireside_play.application.agent_tools import TurnTools, document_index
from fireside_play.config import PlayConfig
from fireside_play.domain.model import EventVisibility, GameEvent, Seat, SeatAgentSession
from fireside_play.domain.ports import SeatAgentSessionRepository
from fireside_play.prompts import GM_BASE, GM_PREP_BASE, SEAT_BASE

if TYPE_CHECKING:
    from fireside_play.application.games import GameService
    from fireside_play.application.rule_tools import RuleToolService
    from fireside_play.application.table import TableService

DraftSink = Callable[[SeatId, str, EventVisibility], None]


def event_message(event: GameEvent, names: dict[SeatId, str]) -> dict[str, object]:
    return {
        "seq": event.seq,
        "kind": event.kind,
        "visibility": event.visibility.kind,
        "group": event.visibility.group,
        "author": names.get(event.author_seat_id, "Table") if event.author_seat_id else "Table",
        "recipients": [names[i] for i in event.visibility.seat_ids if i in names]
        if event.visibility.kind == "seats"
        else [],
        "text": event.text,
        **({"roll": asdict(event.detail.roll)} if event.detail.roll else {}),
        **({"state": asdict(event.detail.state)} if event.detail.state else {}),
        **({"clue": event.detail.knowledge_title} if event.detail.knowledge_title else {}),
        **({"mechanics": event.detail.mechanics} if event.detail.mechanics else {}),
        "voice": event.detail.voice,
    }


class TurnService(BaseService):
    agent_host: AgentHost
    transaction: TransactionScope
    seat_agent_sessions: SeatAgentSessionRepository
    game_service: GameService
    table_service: TableService
    rule_tool_service: RuleToolService
    config: PlayConfig

    async def _instructions(
        self,
        tools: TurnTools,
        seats: Sequence[Seat],
        content: ModuleContent,
        session: SeatAgentSession | None,
        ctx: CallContext,
    ) -> str:
        game, seat, index = tools.game, tools.seat, tools.docs
        game_id = game.id
        if seat.role == "gm":
            snapshot = await self.rule_tool_service.snapshot(game_id) if game.rule_snapshot_id else None
            static = json.dumps(
                {
                    "adventure": content.title,
                    "premise": content.seed,
                    "directory": list(index),
                    "cast": [{"name": s.name, "role": s.role} for s in seats],
                    "core_rules": snapshot.core_markdown if snapshot else "",
                },
                ensure_ascii=False,
            )
            if session is None and not game.plan:
                prep = await self.agent_host.instance("gm", Purpose.gm_prep.value)
                prepared = await prep.run(
                    instructions=GM_PREP_BASE,
                    prompt=static,
                    ctx=ctx,
                    tools=tools.catalogue(prepare=True),
                    output_type=str,
                    max_tool_calls=self.config.max_tool_calls,
                )
                async with tools.write():
                    await self.table_service.write_gm_notes(game_id, plan=prepared.output)
            instructions = GM_BASE + "\n\nFrozen adventure reference\n" + static
        else:
            character = content.entity(seat.entity_id) if seat.entity_id else None
            static = json.dumps(
                {
                    "character": seat.name,
                    "role": seat.role,
                    "goal": seat.goal,
                    "summary": seat.summary,
                    "document": seat.body_markdown,
                    "attributes": character.attributes if character else {},
                },
                ensure_ascii=False,
            )
            instructions = SEAT_BASE + "\n\nCharacter reference\n" + static
        return instructions

    async def run(
        self, game_id: GameId, seat_id: SeatId, *, on_draft: DraftSink | None = None, compact: bool = False
    ) -> None:
        game = await self.game_service.game(game_id)
        seat = await self.game_service.seat(game_id, seat_id)
        if not seat.is_ai:
            raise ValidationError("The seat has a human controller.")
        gm = seat.role == "gm"
        seats = await self.table_service.seats.for_game(game_id)
        names = {s.id: s.name for s in seats}
        session = await self.seat_agent_sessions.get(seat_id)
        cursor = session.last_synced_seq if session else 0
        content = (await self.game_service.version(game)).content
        index = document_index(content) if gm else {}
        visibility = await self.table_service.scene_visibility(game, game.scene_group if gm else seat.scene_group)
        tools = TurnTools(
            game,
            seat,
            index,
            self.table_service,
            self.rule_tool_service,
            self.transaction,
            cursor,
            visibility,
            await self.table_service.game_events.last_seq(game_id),
        )
        ctx = CallContext(game_id=game_id, seat_id=seat_id, model_override=seat.model_id)
        instructions = await self._instructions(tools, seats, content, session, ctx)
        game = await self.game_service.game(game_id)
        fresh = await self.table_service.game_events.visible(game_id, seat.id, after_seq=cursor)
        horizon = fresh[-1].seq if fresh else cursor
        group = game.scene_group if gm else seat.scene_group
        current = [
            {"name": s.name, "role": s.role, "controller": s.occupant.kind, "group": s.scene_group}
            for s in seats
            if gm or s.role == "gm" or s.scene_group == group
        ]
        prompt = json.dumps(
            {
                "beat": "Open the adventure."
                if gm and not session and not any(e.kind == "narration" for e in fresh)
                else "Continue play.",
                "group": group,
                "seats": current,
                **({"pending_speakers": [names[i] for i in game.pending_speakers]} if gm else {}),
                "events": [event_message(e, names) for e in fresh if e.kind != "ooc"],
                "out_of_character": [event_message(e, names) for e in fresh if e.kind == "ooc"],
            },
            ensure_ascii=False,
        )
        instance = await self.agent_host.instance(seat.role, (Purpose.gm_turn if gm else Purpose.seat_turn).value)
        model = self.agent_host.context_model(instance.template, instance.purpose, ctx)

        def stream(text: str) -> None:
            if gm and on_draft:
                on_draft(seat_id, text, tools.visibility)

        result = await instance.run(
            prompt=prompt,
            instructions=instructions,
            output_type=str,
            ctx=ctx,
            tools=tools.catalogue(),
            max_tool_calls=self.config.max_tool_calls,
            history_json=session.messages_json if session else None,
            previous_model=session.model_id if session else None,
            compact=compact,
            private_records=lambda: self._private_records(seat),
            completion_check=tools.check_handoff if gm else None,
            on_output=stream if gm and on_draft else None,
        )
        if not result.session_json:
            raise RuntimeError("The agent harness did not return a durable message history.")
        async with tools.write():
            await self._publish(tools, result.output)
            # Advance only past input actually seen or this turn's own committed tool effects.
            # Concurrent player submissions must be delivered on the next beat.
            for event in await self.table_service.game_events.visible(game_id, seat.id, after_seq=horizon):
                if event.author_seat_id != seat.id and not (event.client_key or "").startswith(
                    f"turn:{seat.id}:{cursor}:"
                ):
                    break
                horizon = event.seq
            await self.seat_agent_sessions.put(
                SeatAgentSession(
                    seat_id=seat.id, model_id=model.id, last_synced_seq=horizon, messages_json=result.session_json
                )
            )

    async def _private_records(self, seat: Seat) -> str:
        game = await self.game_service.game(seat.game_id)
        holder = await self.game_service.seat(game.id, seat.id)
        readers = await self.table_service.seats.for_game(game.id) if seat.role == "gm" else [holder]
        records: dict[str, object] = {}
        if holder.note:
            records["notebook"] = holder.note
        if seat.role == "gm" and game.plan:
            records["plan"] = game.plan
        clues = []
        for reader in readers:
            for entry in await self.table_service.game_knowledge.for_seat(reader.id):
                if entry.source == "revealed":
                    clues.append({"holder": reader.name, "title": entry.title, "text": entry.text})
        if clues:
            records["clues"] = clues
        return json.dumps(records, ensure_ascii=False) if records else ""

    async def _publish(self, tools: TurnTools, output: str) -> None:
        game_id, seat_id = tools.game.id, tools.seat.id
        game = await self.game_service.game(game_id)
        if game.status == "active":
            if tools.seat.role == "gm":
                await self.table_service.narrate(
                    game_id, output, group=tools.visibility.group, client_key=tools.key("narration", None)
                )
                if tools.responders:
                    await self.table_service.call_on(game_id, tools.responders)
            elif not tools.contributed:
                await self.table_service.post(game_id, seat_id, speech=output, client_key=tools.key("text", None))
