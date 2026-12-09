"""The backstage Director: the GM's other side, which reads ahead and keeps the director brief.

It shares the GM persona, uses only read-only tools and writes nothing but the brief, so it can run beside the table.
With a human GM the brief is advice and the table state stays untouched.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from fireside_docs.body_images import project_images_for_play
from fireside_ioc import BaseService
from fireside_kernel.repositories import TransactionScope
from pydantic import JsonValue

from fireside.agents.host import AgentHost
from fireside.models.ids import GameId, SeatId
from fireside.models.llm import CallContext, Purpose
from fireside.models.module import ModuleContent
from fireside.models.play import GameEvent, Seat, StateItem
from fireside.play.config import PlayConfig
from fireside.play.live import state_overlay
from fireside.play.service.agent_tools import TurnTools, documents_by_path
from fireside.play.service.games import gm_seat, is_story_event
from fireside.play.service.turns import event_message, scene_view, stage_events

if TYPE_CHECKING:
    from fireside.play.service.games import GameService
    from fireside.play.service.rule_tools import RuleToolService
    from fireside.play.service.table import TableService
    from fireside.play.service.turns import TurnService

DirectorReason = Literal["open", "scene", "periodic", "request"]

#: Main-stage kinds that count toward a periodic refresh.
_STAGE_KINDS = frozenset({"narration", "speech", "action", "roll"})


@dataclass(frozen=True)
class DirectorTrigger:
    reason: DirectorReason
    #: The latest event the run accounts for.
    through_seq: int
    instructions: tuple[str, ...] = field(default=())


def _request(event: GameEvent) -> str | None:
    value = event.detail.mechanics.get("director_request") if event.kind == "note" else None
    return value if isinstance(value, str) else None


def _backstage(event: GameEvent) -> bool:
    """What the Director reads of the GM's events: the story and every clue, including those given privately."""
    return is_story_event(event) or event.kind == "reveal"


def _event(event: GameEvent, names: dict[SeatId, str], gm: Seat) -> dict[str, object]:
    message = event_message(event, names)
    if event.kind == "reveal" and event.visibility.kind == "seats":
        # A private clue names the characters who received it; the GM sees every clue.
        readers = event.detail.shared or event.visibility.seat_ids
        message["recipients"] = [names[i] for i in readers if i in names and i != gm.id]
    return message


def _live_state(content: ModuleContent, seats: Sequence[Seat], rows: Sequence[StateItem]) -> dict[str, object]:
    """The runtime values play has set: shared game state, and the changed attributes of each document by path.

    Frozen values are left out; the Director reads documents for those. A table opened before state was kept by
    document may still hold the values of a seat without a character document under that seat, named after it.
    """
    overlay = state_overlay(rows)
    shared = overlay.pop("", {})
    names: dict[str, str] = {s.id: s.name for s in seats}
    for path, doc in documents_by_path(content).items():
        names[doc.id] = path
    documents: dict[str, dict[str, JsonValue]] = {}
    for key, values in overlay.items():
        if (name := names.get(key)) is not None:
            documents[name] = values
    return {"shared": shared, "documents": documents}


class DirectorService(BaseService):
    agent_host: AgentHost
    transaction: TransactionScope
    game_service: GameService
    table_service: TableService
    rule_tool_service: RuleToolService
    turn_service: TurnService
    config: PlayConfig

    async def due(self, game_id: GameId) -> DirectorTrigger | None:
        """The trigger for the next Director run, if one is due."""
        game = await self.game_service.game(game_id)
        if game.status != "active":
            return None
        events = self.table_service.game_events
        since = await events.visible(game_id, None, after_seq=game.channel.director_seq)
        through = since[-1].seq if since else game.channel.director_seq
        requests = tuple(text for e in since if (text := _request(e)))
        if not game.director_brief and game.channel.director_seq == 0:
            # Guidance that arrived before the opening run is part of it rather than lost behind it.
            return DirectorTrigger("open", through, requests)
        if requests:
            return DirectorTrigger("request", through, requests)
        narrations = await events.visible(game_id, None, kinds=("narration",), limit=None)
        first_narration = narrations[0].seq if narrations else None
        # The opening beat sets its own first scene; only later scene changes call for a refresh.
        if first_narration is not None and any(e.kind == "scene" and e.seq > first_narration for e in since):
            return DirectorTrigger("scene", through)
        if sum(e.kind in _STAGE_KINDS for e in since) >= self.config.director_period_events:
            return DirectorTrigger("periodic", through)
        return None

    async def run(self, game_id: GameId, trigger: DirectorTrigger) -> None:
        """Read the material, then atomically replace the brief and notify the GM desk."""
        game = await self.game_service.game(game_id)
        seats = await self.table_service.seats.for_game(game_id)
        gm = gm_seat(seats)
        names = {s.id: s.name for s in seats}
        content = (await self.game_service.version(game)).content
        # Whispers, table talk and Director notes stay out; private clues come in with their recipients.
        events = await self.table_service.game_events.visible(
            game_id, gm.id, after_seq=game.channel.director_seq, before_seq=trigger.through_seq + 1
        )
        recent = [e for e in stage_events(events) if _backstage(e)]
        rows = await self.table_service.game_state.for_game(game_id)
        prompt = json.dumps(
            {
                "trigger": trigger.reason,
                **({"instruction": "\n".join(trigger.instructions)} if trigger.instructions else {}),
                "gm_notes": project_images_for_play(gm.note),
                "previous_brief": project_images_for_play(game.director_brief),
                "scene": scene_view(game, seats, content),
                "live_state": _live_state(content, seats, rows),
                "recent_events": [_event(e, names, gm) for e in recent],
            },
            ensure_ascii=False,
        )
        tools = TurnTools(
            game,
            gm,
            content,
            self.table_service,
            self.rule_tool_service,
            self.transaction,
            trigger.through_seq,
            await self.table_service.scene_visibility(game),
            trigger.through_seq,
            role="director",
            doc_types=await self.rule_tool_service.doc_type_keys(game, content),
        )
        # The Director runs on the GM role's model and harness, but the role template's prompt is the front stage's
        # own: the Director shares only the GM persona.
        instance = await self.agent_host.instance("gm", Purpose.gm_prep.value)
        result = await instance.run(
            prompt=prompt,
            instructions=await self.turn_service.director_instructions(game, content, seats),
            output_type=str,
            ctx=CallContext(game_id=game_id, seat_id=gm.id, model_override=gm.model_id),
            tools=tools.catalogue(),
            max_tool_calls=self.config.director_max_tool_calls,
            append_template_prompt=False,
        )
        async with self.transaction():
            await self.table_service.write_director_brief(game_id, result.output, through_seq=trigger.through_seq)


__all__ = ["DirectorReason", "DirectorService", "DirectorTrigger"]
