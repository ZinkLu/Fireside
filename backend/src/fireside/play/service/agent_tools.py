"""Converged tool catalogues for the front-stage GM, the backstage Director and AI seats."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fireside_docs.body_images import extract_body_images, project_images_for_play
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.repositories import TransactionScope
from pydantic import Field

from fireside.agents.loop import LoopTool
from fireside.agents.tools import TurnDeps, define_tool
from fireside.models.ids import SeatId
from fireside.models.module import ModuleContent
from fireside.models.play import EventVisibility, Game, RollComparator, Seat
from fireside.models.world import Entity, document_paths
from fireside.play.live import live_attributes, state_overlay
from fireside.play.service.rule_tools import RuleToolService
from fireside.play.service.table import TableService

ToolRole = Literal["gm", "director", "seat"]
SearchScope = Literal["all", "module", "rule", "world"]

_SEARCH_LIMIT = 30


def document_index(content: ModuleContent) -> dict[str, Entity]:
    """Module documents by directory path."""
    dirs = document_paths(content.file_tree)
    return {"/".join((*dirs.get(e.id, ()), e.name)): e for e in content.entities}


def _searchable(ref: str, doc: Entity) -> str:
    summary = project_images_for_play(doc.summary)
    body = project_images_for_play(doc.body_markdown)
    return f"{ref} {doc.doc_type} {' '.join(doc.aliases)} {summary} {body}".casefold()


def available_sources(content: ModuleContent, rules_title: str) -> dict[str, object]:
    """The reference sources bound to this game; an unbound kind is absent rather than empty."""
    sources: dict[str, object] = {"module": content.title}
    if rules_title:
        sources["rule"] = rules_title
    if content.sources:
        sources["world"] = [source.name for source in content.sources]
    return sources


class TurnTools:
    def __init__(
        self,
        game: Game,
        seat: Seat,
        content: ModuleContent,
        tables: TableService,
        rules: RuleToolService,
        transaction: TransactionScope,
        cursor: int,
        visibility: EventVisibility,
        start_seq: int,
        *,
        role: ToolRole | None = None,
    ) -> None:
        self.game, self.seat, self.content = game, seat, content
        self.tables, self.rules, self.transaction = tables, rules, transaction
        self.role: ToolRole = role or ("gm" if seat.role == "gm" else "seat")
        self.start_seq = start_seq
        self.cursor = cursor
        self.occurrences: Counter[str] = Counter()
        self.contributed = False
        self.passed = False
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
        matches = [
            s
            for s in seats
            if s.role != "gm" and name.strip().casefold() in {n.casefold() for n in (s.id, s.name, *s.aliases)}
        ]
        if len(matches) != 1:
            raise ValidationError(f"Choose an unambiguous seated character name: {name!r}.")
        return matches[0]

    # ---------------------------------------------------------------- reading

    async def search_docs(self, deps: TurnDeps, query: str, scope: SearchScope = "all") -> str:
        """Search this game's frozen reference material and return refs for read_doc.
        Scope narrows the search to the module, the bound rules or the bound worlds; unbound sources are skipped.
        """
        terms = query.casefold().split()
        if not terms:
            raise ValidationError("Supply search words.")
        game = await self.tables.game_service.game(self.game.id)
        searched: list[str] = []
        results: list[dict[str, str]] = []
        if scope in ("all", "module"):
            searched.append("module")
            results.extend(
                {"ref": ref, "type": doc.doc_type, "source": "module"}
                for ref, doc in document_index(self.content).items()
                if all(t in _searchable(ref, doc) for t in terms)
            )
        if scope in ("all", "rule") and game.rule_snapshot_id:
            searched.append("rule")
            paths = await self.rules.search_paths(self.game.id, query, for_play=True)
            results.extend({"ref": f"rule:{path}", "type": "rule", "source": "rule"} for path in paths)
        if scope in ("all", "world") and self.content.sources:
            searched.append("world")
            entries = await self.rules.search_world(self.game.id, query, for_play=True)
            results.extend(
                {"ref": f"world:{entry.world_name}/{entry.name}", "type": entry.doc_type, "source": "world"}
                for entry in entries
            )
        if not searched:
            raise ValidationError(f"No {scope} source is bound to this game. Search the module instead.")
        return json.dumps({"searched": searched, "results": results[:_SEARCH_LIMIT]}, ensure_ascii=False)

    async def read_doc(self, deps: TurnDeps, ref: str) -> str:
        """Read a frozen document by path, unique name or alias; prefix rule: or world: for bound references.
        Returns its body, live attributes, image labels and, for a seated character, presence and controller.
        """
        game = await self.tables.game_service.game(self.game.id)
        doc, module_doc_id = await self.tables.resolve_frozen_doc(game, ref)
        # Runtime values overlay module documents only; bound rule and world material reads as frozen.
        overlay = state_overlay(await self.tables.game_state.for_game(game.id)) if module_doc_id else {}
        payload: dict[str, object] = {
            "name": doc.name,
            "type": doc.doc_type,
            "summary": project_images_for_play(doc.summary),
            "attributes": live_attributes(doc, overlay),
            "body": project_images_for_play(doc.body_markdown),
        }
        images = extract_body_images(doc.body_markdown)
        if images:
            payload["images"] = [img.alt.strip() or str(i) for i, img in enumerate(images, 1)]
        seat = next(
            (s for s in await self.tables.seats.for_game(game.id) if s.role != "gm" and s.entity_id == doc.id), None
        )
        if seat is not None:
            payload["seat"] = {"on_scene": seat.on_scene, "controller": seat.occupant.kind}
        return json.dumps(payload, ensure_ascii=False)

    # ---------------------------------------------------------------- mechanics

    async def roll_dice(
        self,
        deps: TurnDeps,
        formula: str,
        actor: str,
        reason: str,
        basis: str = "",
        target: int | None = None,
        comparator: RollComparator = ">=",
        secret: bool = False,
    ) -> str:
        """Roll for an unseated actor, damage or a hidden check. Use kh/kl for keep-high/low pools.
        Basis records how the modifier was derived from live attributes and rules, for example
        "WIS 13 (+1) + proficiency 2, Perception trained". Secret rolls stay behind the screen.
        """
        key = self.key("roll_dice", [formula, actor, reason, basis, target, comparator, secret])
        async with self.write():
            e = await self.tables.gm_roll(
                self.game.id,
                actor,
                reason,
                formula=formula,
                target=target,
                comparator=comparator,
                secret=secret,
                basis=basis,
                client_key=key,
            )
        return json.dumps(e.detail.roll.model_dump(), ensure_ascii=False) if e.detail.roll else e.text

    async def request_player_roll(
        self,
        deps: TurnDeps,
        seat: str,
        formula: str,
        reason: str,
        basis: str = "",
        target: int | None = None,
        comparator: RollComparator = ">=",
    ) -> str:
        """Ask an on-scene seated character for a check; for a saving throw, select the defending seat.
        Read the roller's live attributes first and state the derivation in basis. A recorded skill total
        already includes proficiency. AI controllers roll at once; a human rolls on their own click.
        """
        key = self.key("request_player_roll", [seat, formula, reason, basis, target, comparator])
        async with self.write():
            s = await self.resolve_seat(seat)
            e = await self.tables.request_roll(
                self.game.id,
                s.id,
                reason,
                formula=formula,
                target=target,
                comparator=comparator,
                basis=basis,
                client_key=key,
            )
        return (
            json.dumps(e.detail.roll.model_dump(), ensure_ascii=False)
            if e.detail.roll
            else "Waiting for the human to roll."
        )

    async def calculate(self, deps: TurnDeps, code: str, reason: str, secret: bool = True) -> str:
        """Run deterministic top-level Python without imports over read-only inputs: docs[ref] (live attributes of
        module documents by path or unique name), state (shared game state) and rolls (totals of past rolls,
        oldest first). The value is the final expression, or the variable result if you assign one.
        To persist changes, end the code with {'result': value, 'apply': [{'doc': ref, 'key': key, 'value': value}]}
        as its final expression; omit doc for shared state, and a value of None clears the runtime value back to
        the frozen attribute. Values are checked against the rule's attribute types. committed_edits lists each
        committed edit with its doc, key, previous and value. Keep secret true for private inputs.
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

    # ---------------------------------------------------------------- the stage

    def _scene_feedback(self, game: Game, entered: Sequence[str], left: Sequence[str]) -> str:
        parts = []
        if entered:
            parts.append(f"entered: {', '.join(entered)}")
        if left:
            parts.append(f"left: {', '.join(left)}")
        presence = f" ({'; '.join(parts)})" if parts else ""
        doc = self.content.entity(game.scene.place) if game.scene.place is not None else None
        if doc is None:
            return f"Scene updated{presence}."
        body_imgs = extract_body_images(doc.body_markdown)
        labels = [img.alt.strip() or str(i) for i, img in enumerate(body_imgs, 1)]
        if game.scene.image is not None:
            matched = next(
                (img.alt.strip() or str(i) for i, img in enumerate(body_imgs, 1) if img.asset_id == game.scene.image),
                "avatar" if doc.avatar_ref == game.scene.image else "selected",
            )
            return f"Scene updated{presence} (place: {doc.name}, image: {matched})."
        if labels:
            avail = ", ".join(labels)
            return f"Scene updated{presence} (place: {doc.name}, image: default; alternates via image=...: {avail})."
        return f"Scene updated{presence}."

    async def update_scene(
        self,
        deps: TurnDeps,
        title: Annotated[
            str | None,
            Field(description="Public scene heading text only; does not change the visual background."),
        ] = None,
        time: Annotated[str | None, Field(description="Established in-world time for the scene.")] = None,
        place: Annotated[
            str | None,
            Field(description="Frozen location document path or name (sets default location image); pass '' to clear."),
        ] = None,
        image: Annotated[
            str | None,
            Field(
                description=(
                    "Visual backdrop override: an exact [image: label], 1-based index, or 'avatar' from the place "
                    "document; pass '' to revert to the default location image."
                )
            ),
        ] = None,
        add_members: Annotated[
            list[str] | None, Field(description="Seated characters who enter the scene; everyone else stays.")
        ] = None,
        remove_members: Annotated[
            list[str] | None, Field(description="Seated characters who leave the scene; everyone else stays.")
        ] = None,
    ) -> str:
        """Update the shared scene. The public title describes only what on-scene characters perceive.
        Use add_members and remove_members for entrances and exits; presence changes alone add no heading.
        Pass place and image to change the location art, or '' to clear them.
        """
        async with self.write():
            added = [await self.resolve_seat(s) for s in add_members or ()]
            removed = [await self.resolve_seat(s) for s in remove_members or ()]
            kwargs: dict[str, object] = {
                "title": title,
                "time": time,
                "add_members": [s.id for s in added],
                "remove_members": [s.id for s in removed],
                "client_key": self.key(
                    "update_scene", [title, time, place, image, [s.id for s in added], [s.id for s in removed]]
                ),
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
        return self._scene_feedback(game, [s.name for s in added], [s.name for s in removed])

    async def npc_speak(self, deps: TurnDeps, name: str, speech: str = "", action: str = "") -> str:
        """Voice an unseated extra's speech or action. Seated characters speak for themselves through call_on.
        Use narration for scenery and objects.
        """
        async with self.write():
            await self.tables.speak_as(
                self.game.id,
                name,
                speech=speech,
                action=action,
                client_key=self.key("npc_speak", [name, speech, action]),
            )
        return "Published."

    async def give_clue(
        self,
        deps: TurnDeps,
        title: str = "",
        text: str = "",
        doc: str | None = None,
        image: str | None = None,
        seats: list[str] | None = None,
    ) -> str:
        """Reveal a clue, handout or illustration. Without seats it is shown to the whole scene in the story.
        With seats, only those characters receive it and each decides whether to share it.
        Doc names a frozen document by path or name; image picks a body image label, 1-based index or 'avatar'.
        """
        async with self.write():
            ids = [(await self.resolve_seat(s)).id for s in seats or ()]
            await self.tables.reveal(
                self.game.id,
                seats=ids,
                title=title,
                text=text,
                doc=doc,
                image=image,
                client_key=self.key("give_clue", [ids, title, text, doc, image]),
            )
        return await self._delivery_receipt(ids)

    async def _delivery_receipt(self, recipients: Sequence[SeatId]) -> str:
        """Who received the clue and who will hear the next narration, without echoing the clue itself."""
        seats = await self.tables.seats.for_game(self.game.id)
        audience = [s.name for s in seats if self.visibility.visible_to(s.id)]
        if not recipients:
            return json.dumps({"delivered_via": "public clue", "audience": audience}, ensure_ascii=False)
        return json.dumps(
            {
                "delivered_via": "private clue",
                "recipients": [s.name for s in seats if s.id in recipients],
                "next_narration": {"channel": "scene", "audience": audience},
                "reminder": (
                    "Describe what the scene can witness. "
                    "Leave the private finding and whether to share it to its recipients."
                ),
            },
            ensure_ascii=False,
        )

    async def call_on(self, deps: TurnDeps, seats: list[str]) -> str:
        """Give the floor to on-scene seated characters in order once your narration is published.
        One seat means an immediate decision you adjudicate next; two or three seats hold a short discussion
        in turn before your next ruling.
        """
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
                "If play has reached its agreed conclusion, call end_game with your closing narration instead. "
                "Your earlier tool actions have already taken effect."
            )
        return None

    async def write_note(self, deps: TurnDeps, markdown: str) -> str:
        """Replace your own private Markdown scratchpad."""
        async with self.write():
            await self.tables.write_note(self.game.id, self.seat.id, markdown)
        return "Notebook saved."

    async def notify_director(self, deps: TurnDeps, instruction: str) -> str:
        """Ask your backstage self to refresh the Director brief, for example after the party leaves the plan.
        It runs in the background; keep playing this beat.
        """
        async with self.write():
            await self.tables.request_director(
                self.game.id, instruction, client_key=self.key("notify_director", instruction)
            )
        return "The Director will refresh the brief in the background. Continue the scene."

    async def end_game(
        self,
        deps: TurnDeps,
        outcome: Annotated[
            str,
            Field(description="Your closing narration, the epilogue everyone on scene reads; split beats with ///."),
        ],
    ) -> str:
        """End play once it reaches its agreed conclusion. The outcome is published as your closing narration in the
        story and the transcript, so write the epilogue there: text outside this call is not shown, and nobody is
        called on afterwards.
        """
        if not outcome.strip():
            raise ValidationError("Write the closing narration as the outcome.")
        async with self.write():
            await self.tables.end(self.game.id, outcome=outcome)
        return "Game ended with your closing narration."

    # ---------------------------------------------------------------- seats

    async def act(self, deps: TurnDeps, speech: str = "", action: str = "") -> str:
        """Speak, act or both as your character, then yield the floor."""
        if self.contributed or self.passed:
            raise ValidationError("Your turn is already over.")
        async with self.write():
            await self.tables.post(
                self.game.id, self.seat.id, speech=speech, action=action, client_key=self.key("act", [speech, action])
            )
            self.contributed = True
        return "Contribution published."

    async def pass_turn(self, deps: TurnDeps, reason: str = "") -> str:
        """Yield the floor without speaking when you have nothing meaningful to add. The reason stays private."""
        if self.contributed or self.passed:
            raise ValidationError("Your turn is already over.")
        async with self.write():
            await self.tables.pass_turn(self.game.id, self.seat.id)
            self.passed = True
        return "Turn passed."

    def catalogue(self) -> tuple[LoopTool, ...]:
        if self.role == "director":
            functions = (self.search_docs, self.read_doc)
        elif self.role == "gm":
            functions = (
                self.search_docs,
                self.read_doc,
                self.roll_dice,
                self.request_player_roll,
                self.calculate,
                self.update_scene,
                self.npc_speak,
                self.give_clue,
                self.call_on,
                self.write_note,
                self.notify_director,
                self.end_game,
            )
        else:
            functions = (self.act, self.pass_turn, self.write_note)
        terminal = (self.act, self.pass_turn, self.end_game)
        return tuple(define_tool(f, terminal=f in terminal) for f in functions)


__all__ = ["SearchScope", "ToolRole", "TurnTools", "available_sources", "document_index"]
