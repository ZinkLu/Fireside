"""Stable tool catalogues scoped to a single seat and controller."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict

from fireside_agents.loop import LoopTool
from fireside_agents.tools import TurnDeps, define_tool
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, ValidationError
from fireside_kernel.ids import EntityId, SeatId
from fireside_kernel.repositories import TransactionScope
from fireside_world.domain.model import Entity
from fireside_world.domain.modules import ModuleContent, document_paths

from fireside_play.application.rule_tools import RuleToolService
from fireside_play.application.table import TableService
from fireside_play.domain.model import EventVisibility, Game, RollComparator, Seat


def document_index(content: ModuleContent) -> dict[str, Entity]:
    dirs = document_paths(content.file_tree)
    return {"/".join((*dirs.get(e.id, ()), e.name)): e for e in content.entities}


class TurnTools:
    def __init__(
        self,
        game: Game,
        seat: Seat,
        docs: dict[str, Entity],
        tables: TableService,
        rules: RuleToolService,
        transaction: TransactionScope,
        cursor: int,
        visibility: EventVisibility,
        start_seq: int,
    ) -> None:
        self.game, self.seat, self.docs = game, seat, docs
        self.tables, self.rules, self.transaction = tables, rules, transaction
        self.start_seq = start_seq
        self.cursor = cursor
        self.occurrences: Counter[str] = Counter()
        self.contributed = False
        self.responders: tuple[SeatId, ...] = ()
        self.visibility = visibility

    def key(self, action: str, arguments: object) -> str:
        digest = hashlib.sha256(
            json.dumps([action, arguments], sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        index = self.occurrences[digest]
        self.occurrences[digest] += 1
        return f"turn:{self.seat.id}:{self.cursor}:{digest}:{index}"

    @asynccontextmanager
    async def write(self) -> AsyncGenerator[None, None]:
        async with self.transaction():
            fresh = await self.tables.game_service.seat(self.game.id, self.seat.id)
            game = await self.tables.game_service.game(self.game.id)
            changes = await self.tables.game_events.visible(
                self.game.id, fresh.id, after_seq=self.start_seq, kinds=("system",)
            )
            interrupted = any(e.detail.mechanics.get("controller_changed") == fresh.id for e in changes)
            if (
                interrupted
                or not fresh.is_ai
                or fresh.model_id != self.seat.model_id
                or fresh.scene_group != self.seat.scene_group
                or game.pace == "paused"
            ):
                raise DomainError(ErrorCode.E_INTERRUPTED, "The controller, model or pace changed during this turn.")
            yield

    async def resolve_seat(self, name: str) -> Seat:
        seats = await self.tables.seats.for_game(self.game.id)
        matches = [s for s in seats if name.casefold() in {n.casefold() for n in (s.id, s.name, *s.aliases)}]
        if len(matches) != 1:
            raise ValidationError(f"Choose an unambiguous seat name or ID: {name!r}.")
        return matches[0]

    async def read_doc(self, deps: TurnDeps, path: str) -> str:
        """Read a frozen module document by its directory path."""
        doc = self.docs.get(path)
        if doc is None:
            raise NotFound("document", path)
        return json.dumps(
            {"name": doc.name, "summary": doc.summary, "attributes": doc.attributes, "body": doc.body_markdown},
            ensure_ascii=False,
        )

    async def search_module(self, deps: TurnDeps, query: str) -> list[str]:
        """Find module paths containing the given words."""
        terms = query.casefold().split()
        return [
            p
            for p, d in self.docs.items()
            if all(t in (p + " " + d.summary + " " + d.body_markdown).casefold() for t in terms)
        ][:40]

    async def search_rules(self, deps: TurnDeps, query: str) -> str:
        """Search the bound rule snapshot and return matching document paths."""
        return await self.rules.search(self.game.id, query)

    async def read_rule(self, deps: TurnDeps, path: str) -> str:
        """Read a linked rule title or a path returned by search_rules in this game's rule snapshot."""
        return await self.rules.read(self.game.id, path)

    async def search_world(self, deps: TurnDeps, query: str) -> str:
        """Find matching entries in this adventure's pinned public worlds, including local overrides."""
        results = await self.rules.search_world(self.game.id, query)
        return json.dumps(
            [
                {
                    "name": r.name,
                    "world": r.world_name,
                    "type": r.doc_type,
                    "snapshot_id": r.snapshot_id,
                    "document_id": r.document_id,
                }
                for r in results
            ],
            ensure_ascii=False,
        )

    async def read_world(self, deps: TurnDeps, snapshot_id: str, document_id: str) -> str:
        """Read one effective world entry returned by search_world."""
        doc = await self.rules.read_world(self.game.id, snapshot_id, EntityId(document_id))
        return json.dumps(
            {"name": doc.name, "attributes": doc.attributes, "body": doc.body_markdown}, ensure_ascii=False
        )

    async def inspect_seat(self, deps: TurnDeps, seat: str) -> str:
        """Inspect a seat's current group, notebook, character document and live attributes."""
        s = await self.resolve_seat(seat)
        state = await self.tables.game_state.for_game(self.game.id)
        return json.dumps(
            {
                "name": s.name,
                "group": s.scene_group,
                "controller": s.occupant.kind,
                "document": s.body_markdown,
                "note": s.note,
                "state": {i.key: i.value for i in state if i.seat_id == s.id},
            },
            ensure_ascii=False,
        )

    async def roll_dice(
        self,
        deps: TurnDeps,
        formula: str,
        actor: str,
        target: int | None = None,
        comparator: RollComparator = ">=",
        secret: bool = False,
    ) -> str:
        """Roll real dice for the actor making the roll, including an unseated defender making a save.
        Use kh/kl for keep-high/low pools. Hidden details are GM-only.
        """
        key = self.key("roll_dice", [formula, actor, target, comparator, secret])
        async with self.write():
            e = await self.tables.gm_roll(
                self.game.id,
                actor,
                formula=formula,
                target=target,
                comparator=comparator,
                secret=secret,
                client_key=key,
            )
        return json.dumps(asdict(e.detail.roll), ensure_ascii=False) if e.detail.roll else e.text

    async def request_player_roll(
        self,
        deps: TurnDeps,
        seat: str,
        formula: str,
        reason: str,
        target: int | None = None,
        comparator: RollComparator = ">=",
    ) -> str:
        """Request a check from its actual roller. For a saving throw, select the defending seat.
        Use roll_dice for an unseated defender. Inspect the roller's attributes to verify every bonus.
        AI rolls immediately. Wait for a human's click.
        """
        key = self.key("request_player_roll", [seat, formula, reason, target, comparator])
        async with self.write():
            s = await self.resolve_seat(seat)
            e = await self.tables.request_roll(
                self.game.id, s.id, reason, formula=formula, target=target, comparator=comparator, client_key=key
            )
        return (
            json.dumps(asdict(e.detail.roll), ensure_ascii=False) if e.detail.roll else "Waiting for the human to roll."
        )

    async def calculate(self, deps: TurnDeps, code: str, reason: str, secret: bool = True) -> str:
        """Evaluate deterministic Python with docs[name], state['seats'][name], state['game'] and rolls (past totals).
        Inputs are read-only. For a durable change, return {'result': value, 'apply': [{'seat': name,
        'key': key, 'value': value}]}. Omit seat for shared state. A pure expression commits zero edits.
        The response reports the number of committed edits. Keep secret true for private inputs.
        """
        key = self.key("calculate", [code, reason, secret])
        calc, seq = await self.tables.prepare_calculation(self.game.id, code, reason)
        async with self.write():
            event = await self.tables.record_calculation(
                self.game.id, calc, expected_seq=seq, client_key=key, secret=secret
            )
        return json.dumps(
            {"result": event.detail.mechanics["result"], "committed_edits": event.detail.mechanics["committed_edits"]},
            ensure_ascii=False,
        )

    async def _delivery_receipt(self, channel: str, recipients: Sequence[SeatId]) -> str:
        seats = await self.tables.seats.for_game(self.game.id)
        return json.dumps(
            {
                "delivered_via": channel,
                "recipients": [s.name for s in seats if s.id in recipients],
                "next_narration": {
                    "channel": "scene",
                    "group": self.visibility.group,
                    "audience": [s.name for s in seats if self.visibility.visible_to(s.id)],
                },
                "reminder": (
                    "Describe what the scene can witness. "
                    "Leave the private finding and whether to share it to its recipients."
                ),
            },
            ensure_ascii=False,
        )

    async def give_clue(self, deps: TurnDeps, seats: list[str], title: str, text: str) -> str:
        """Deliver private knowledge to exact seat names. Each recipient controls its disclosure to others."""
        if not seats:
            raise ValidationError("Supply at least one seat.")
        async with self.write():
            ids = [(await self.resolve_seat(s)).id for s in seats]
            await self.tables.reveal(
                self.game.id, ids[0], title, text, also=ids[1:], client_key=self.key("give_clue", [ids, title, text])
            )
        return await self._delivery_receipt("private clue", ids)

    async def whisper(self, deps: TurnDeps, seat: str, text: str) -> str:
        """Send a private message to the named seat."""
        async with self.write():
            recipient = await self.resolve_seat(seat)
            await self.tables.whisper(
                self.game.id,
                recipient.id,
                text,
                sender=self.seat.id,
                client_key=self.key("whisper", [recipient.id, text]),
            )
        return await self._delivery_receipt("private whisper", [recipient.id])

    async def npc_speak(self, deps: TurnDeps, name: str, speech: str = "", action: str = "") -> str:
        """Publish an actual unseated character's speech or action. Use narration for scenery and objects."""
        async with self.write():
            await self.tables.speak_as(
                self.game.id,
                name,
                speech=speech,
                action=action,
                client_key=self.key("npc_speak", [name, speech, action]),
            )
        return "Published."

    async def update_scene(
        self,
        deps: TurnDeps,
        group: str,
        title: str | None = None,
        time: str | None = None,
        members: list[str] | None = None,
    ) -> str:
        """Select the narration group. Its public title must describe only what members can perceive.
        Optional members replace its membership. Supply an established time.
        """
        async with self.write():
            ids = [(await self.resolve_seat(s)).id for s in members] if members is not None else None
            game = await self.tables.set_scene(
                self.game.id,
                group=group,
                title=title,
                time=time,
                members=ids,
                client_key=self.key("update_scene", [group, title, time, ids]),
            )
            self.visibility = await self.tables.scene_visibility(game)
        return "Scene selected."

    async def call_on(self, deps: TurnDeps, seats: list[str]) -> str:
        """Invite the named seats to respond in order before the next GM ruling."""
        async with self.write():
            ids = [(await self.resolve_seat(s)).id for s in seats]
            self.responders = await self.tables.validate_speakers(
                await self.tables.game_service.game(self.game.id), ids
            )
        return "These seats will be called when the narration is published."

    async def check_handoff(self) -> str | None:
        game = await self.tables.game_service.game(self.game.id)
        if self.responders or game.status != "active" or game.pending_roll or game.pending_speakers:
            return None
        seats = await self.tables.seats.for_game(self.game.id)
        if any(s.role != "gm" and s.scene_group == game.scene_group for s in seats):
            return (
                "Call call_on with exactly the seats whose decisions are due, in the established order. "
                "For an individual turn, select only that seat. Then deliver your narration. "
                "Your earlier tool actions have already taken effect."
            )
        return None

    async def write_note(self, deps: TurnDeps, markdown: str) -> str:
        """Replace your own private Markdown notebook."""
        async with self.write():
            await self.tables.write_note(self.game.id, self.seat.id, markdown)
        return "Notebook saved."

    async def end_game(self, deps: TurnDeps, outcome: str) -> str:
        """End play with the agreed outcome."""
        async with self.write():
            await self.tables.end(self.game.id, outcome=outcome)
        return "Game ended."

    async def act(self, deps: TurnDeps, speech: str = "", action: str = "") -> str:
        """Publish your character's speech, action or both."""
        if self.contributed:
            raise ValidationError("Your contribution has already been published.")
        async with self.write():
            await self.tables.post(
                self.game.id, self.seat.id, speech=speech, action=action, client_key=self.key("act", [speech, action])
            )
            self.contributed = True
        return "Contribution published."

    async def whisper_gm(self, deps: TurnDeps, text: str) -> str:
        """Send a private message to the GM."""
        async with self.write():
            await self.tables.whisper(
                self.game.id, self.seat.id, text, sender=self.seat.id, client_key=self.key("whisper_gm", text)
            )
        return "Whisper delivered."

    def catalogue(self, *, prepare: bool = False) -> tuple[LoopTool, ...]:
        queries = (
            self.read_doc,
            self.search_module,
            self.search_rules,
            self.read_rule,
            self.search_world,
            self.read_world,
            self.inspect_seat,
        )
        if prepare:
            functions = queries
        elif self.seat.role == "gm":
            functions = (
                *queries,
                self.roll_dice,
                self.request_player_roll,
                self.calculate,
                self.give_clue,
                self.whisper,
                self.npc_speak,
                self.update_scene,
                self.call_on,
                self.write_note,
                self.end_game,
            )
        else:
            functions = (self.act, self.whisper_gm, self.write_note)
        return tuple(define_tool(f, terminal=f in (self.act, self.end_game)) for f in functions)
