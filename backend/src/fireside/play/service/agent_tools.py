"""Stable tool catalogues scoped to a single seat and controller."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import Annotated

from fireside_docs.body_images import extract_body_images, project_images_for_play
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, ValidationError
from fireside_kernel.repositories import TransactionScope
from pydantic import Field

from fireside.agents.loop import LoopTool
from fireside.agents.tools import TurnDeps, define_tool
from fireside.models.ids import EntityId, SeatId
from fireside.models.module import ModuleContent
from fireside.models.play import EventVisibility, Game, RollComparator, Seat
from fireside.models.world import Entity, document_paths
from fireside.play.service.rule_tools import RuleToolService
from fireside.play.service.table import TableService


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
                or fresh.on_scene != self.seat.on_scene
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

    def resolve_doc(self, ref: str) -> Entity:
        query = ref.strip().strip("/")
        if not query:
            raise ValidationError("Supply a document path or name.")
        if query in self.docs:
            return self.docs[query]
        lower = query.casefold()
        by_path = [doc for path, doc in self.docs.items() if path.casefold() == lower]
        if len(by_path) == 1:
            return by_path[0]
        by_id = [doc for doc in self.docs.values() if doc.id == query]
        if len(by_id) == 1:
            return by_id[0]
        by_name = [doc for doc in self.docs.values() if doc.name.casefold() == lower]
        if len(by_name) == 1:
            return by_name[0]
        if len(by_name) > 1:
            raise ValidationError(f"Ambiguous document name {ref!r}; use its full directory path.")
        by_alias = [doc for doc in self.docs.values() if any(alias.casefold() == lower for alias in doc.aliases)]
        if len(by_alias) == 1:
            return by_alias[0]
        if len(by_alias) > 1:
            raise ValidationError(f"Ambiguous document alias {ref!r}; use its full directory path.")
        raise ValidationError(f"Unknown document {ref!r}. Use a path from the module directory.")

    async def read_doc(self, deps: TurnDeps, path: str) -> str:
        """Read a frozen module document by its directory path."""
        doc = self.docs.get(path)
        if doc is None:
            raise NotFound("document", path)
        body_imgs = extract_body_images(doc.body_markdown)
        payload: dict[str, object] = {
            "name": doc.name,
            "summary": project_images_for_play(doc.summary),
            "attributes": doc.attributes,
            "body": project_images_for_play(doc.body_markdown),
        }
        if body_imgs:
            payload["images"] = [img.alt.strip() or str(i) for i, img in enumerate(body_imgs, 1)]
        return json.dumps(payload, ensure_ascii=False)

    async def search_module(self, deps: TurnDeps, query: str) -> list[str]:
        """Find module paths containing the given words."""
        terms = query.casefold().split()
        return [
            p
            for p, d in self.docs.items()
            if all(
                t
                in (
                    p + " " + project_images_for_play(d.summary) + " " + project_images_for_play(d.body_markdown)
                ).casefold()
                for t in terms
            )
        ][:40]

    async def search_rules(self, deps: TurnDeps, query: str) -> str:
        """Search the bound rule snapshot and return matching document paths."""
        return await self.rules.search(self.game.id, query, for_play=True)

    async def read_rule(self, deps: TurnDeps, path: str) -> str:
        """Read a linked rule title or a path returned by search_rules in this game's rule snapshot."""
        return project_images_for_play(await self.rules.read(self.game.id, path))

    async def search_world(self, deps: TurnDeps, query: str) -> str:
        """Find matching entries in this adventure's pinned public worlds, including local overrides."""
        results = await self.rules.search_world(self.game.id, query, for_play=True)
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
            {"name": doc.name, "attributes": doc.attributes, "body": project_images_for_play(doc.body_markdown)},
            ensure_ascii=False,
        )

    async def inspect_seat(self, deps: TurnDeps, seat: str) -> str:
        """Inspect whether a seat is on scene, and its notebook, character document and live attributes."""
        s = await self.resolve_seat(seat)
        state = await self.tables.game_state.for_game(self.game.id)
        return json.dumps(
            {
                "name": s.name,
                "on_scene": s.on_scene,
                "controller": s.occupant.kind,
                "document": project_images_for_play(s.body_markdown),
                "note": project_images_for_play(s.note),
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
        return json.dumps(e.detail.roll.model_dump(), ensure_ascii=False) if e.detail.roll else e.text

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
            json.dumps(e.detail.roll.model_dump(), ensure_ascii=False)
            if e.detail.roll
            else "Waiting for the human to roll."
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
                    "audience": [s.name for s in seats if self.visibility.visible_to(s.id)],
                },
                "reminder": (
                    "Describe what the scene can witness. "
                    "Leave the private finding and whether to share it to its recipients."
                ),
            },
            ensure_ascii=False,
        )

    async def give_clue(
        self,
        deps: TurnDeps,
        seats: list[str],
        title: str,
        text: str,
        doc: str | None = None,
        image: str | None = None,
    ) -> str:
        """Deliver private knowledge to exact seat names. Each recipient controls its disclosure to others.
        Optional doc names a frozen document path or name, and optional image selects a body image label, 1-based index,
        or 'avatar' within that document to attach to the reveal event.
        """
        if not seats:
            raise ValidationError("Supply at least one seat.")
        async with self.write():
            ids = [(await self.resolve_seat(s)).id for s in seats]
            await self.tables.reveal(
                self.game.id,
                ids[0],
                title,
                text,
                also=ids[1:],
                doc=doc,
                image=image,
                client_key=self.key("give_clue", [ids, title, text, doc, image]),
            )
        return await self._delivery_receipt("private clue", ids)

    async def show_image(
        self,
        deps: TurnDeps,
        doc: str,
        image: str | None = None,
        caption: str = "",
    ) -> str:
        """Show an illustration from any GM-readable frozen document in the shared story stream.
        Reference the document by path or name and optional image by its alt label, 1-based index, or 'avatar'.
        """
        async with self.write():
            await self.tables.narrate(
                self.game.id,
                caption,
                doc=doc,
                image=image,
                client_key=self.key("show_image", [doc, image, caption]),
            )
        return "Image displayed to the current scene."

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

    def _scene_feedback(self, game: Game) -> str:
        if game.scene.place is None:
            return "Scene updated."
        doc = next((d for d in self.docs.values() if d.id == game.scene.place), None)
        if doc is None:
            return "Scene updated."
        body_imgs = extract_body_images(doc.body_markdown)
        labels = [img.alt.strip() or str(i) for i, img in enumerate(body_imgs, 1)]
        if game.scene.image is not None:
            matched = next(
                (img.alt.strip() or str(i) for i, img in enumerate(body_imgs, 1) if img.asset_id == game.scene.image),
                "avatar" if doc.avatar_ref == game.scene.image else "selected",
            )
            return f"Scene updated (place: {doc.name}, image: {matched})."
        if labels:
            avail = ", ".join(labels)
            return f"Scene updated (place: {doc.name}, image: default; alternate images via image=...: {avail})."
        return "Scene updated."

    async def update_scene(
        self,
        deps: TurnDeps,
        title: Annotated[
            str | None,
            Field(description="Public scene heading text only; does not change the visual background."),
        ] = None,
        time: Annotated[
            str | None,
            Field(description="Established in-world time for the scene."),
        ] = None,
        place: Annotated[
            str | None,
            Field(description="Frozen location document path or name (sets default location image); pass '' to clear."),
        ] = None,
        image: Annotated[
            str | None,
            Field(
                description=(
                    "Visual backdrop override: pass an exact [image: label], 1-based index, or 'avatar' "
                    "from the place document to switch scene art; pass '' to revert to the default location image."
                )
            ),
        ] = None,
        members: Annotated[
            list[str] | None,
            Field(description="Replace the seated characters currently on scene."),
        ] = None,
    ) -> str:
        """Update the shared scene. Its public title describes only what on-scene characters perceive (text only).
        Pass place (a frozen document path or name) to set the current location and its default image, or '' to clear.
        Pass image (a body image label from that place document, 1-based index, or 'avatar') to switch the scene
        background to an alternate visual state, or '' to clear the override.
        Optional members replace the seated characters on scene. Supply an established time.
        """
        async with self.write():
            ids = [(await self.resolve_seat(s)).id for s in members] if members is not None else None
            kwargs: dict[str, object] = {
                "title": title,
                "time": time,
                "members": ids,
                "client_key": self.key("update_scene", [title, time, place, image, ids]),
            }
            if place is not None:
                kwargs["place"] = place
            if image is not None:
                kwargs["image"] = image
            game = await self.tables.set_scene(
                self.game.id,
                **kwargs,  # pyrefly: ignore[bad-argument-type]
            )
            self.visibility = await self.tables.scene_visibility(game)
        return self._scene_feedback(game)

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
        if any(s.role != "gm" and s.on_scene for s in seats):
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
                self.show_image,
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
