"""Converged tool catalogues for the World Interpreter's Narrator and Director, and for AI seats."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import AsyncGenerator, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Annotated, Literal

from fireside_docs.body_images import extract_body_images, project_images_for_play
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.repositories import TransactionScope
from pydantic import BaseModel, ConfigDict, Field

from fireside_agents.loop import LoopTool
from fireside_agents.tools import TurnDeps, define_tool
from fireside_models.ids import GameId, SeatId
from fireside_models.module import ModuleContent
from fireside_models.play import EventVisibility, Game, RollAction, RollComparator, Seat, SpeakAction, VoiceAction
from fireside_models.world import Entity, document_paths
from fireside_play.dice import parse_formula
from fireside_play.live import live_attributes, state_overlay
from fireside_play.overlay import Search
from fireside_play.service.rule_tools import LIST_LIMIT, LIST_MAX, RuleToolService, Scope
from fireside_play.service.table import CALCULATION_RESULT_NOTE, TableService, prose

ToolRole = Literal["gm", "director", "seat"]
HandoffKind = Literal["speak", "roll", "end"]
#: What a tool wants a seated character for: scene membership, a check or a private clue.
SeatUse = Literal["scene", "roll", "clue"]
#: Who a speak handoff gives the floor to: a seated character, or an unseated figure the Narrator voices in turn.
Speaker = SpeakAction | VoiceAction

#: What the Narrator does instead when the name it passed belongs to an extra, which has no seat.
_EXTRA_RECOVERY: dict[SeatUse, str] = {
    "scene": (
        "Leave it out of add_members and remove_members: narrate its entrance or exit, and name it in a speak "
        "handoff when it should speak or act."
    ),
    "roll": (
        "Roll for it yourself with roll_dice and narrate the result; a roll handoff takes seated characters only."
    ),
    "clue": (
        "It cannot hold a private clue: name seated characters in seats, or omit seats to show the clue to the "
        "whole scene."
    ),
}

#: The completion check's request for a handoff the Narrator's beat still owes.
HANDOFF_DUE = (
    "Call handoff once before you finish. Use kind speak with exactly the speakers whose words or decisions are due, "
    "in the established order, seated characters and the extras you voice alike; for an individual turn, name only "
    "that one. Use kind roll when the beat needs seated characters' checks. If play has reached its agreed "
    "conclusion, use kind end with the story's closing lines as outcome."
)
#: What a beat that owes its handoff and has written no narration block yet does after the handoff.
NARRATE_AFTER_HANDOFF = (
    "Then write the beat's narration inside <narration>...</narration>, the only text the table reads. Your earlier "
    "tool actions have already taken effect."
)
#: The completion check's request for the narration of a beat that has written no narration block.
NARRATION_DUE = (
    "Nothing in this beat is public yet: the table reads only what you write inside <narration>...</narration>, and "
    "everything outside that tag stays private. Write the beat's narration in a <narration> block now. Your earlier "
    "tool actions have already taken effect."
)
#: What a beat that has narrated already does once it hands the floor over.
NARRATED = (
    "Your earlier tool actions have already taken effect, and every <narration> block you have written is part of "
    "this beat and is published as written, so never repeat one. After the handoff, write a new <narration> block "
    "only for what they do not already say; otherwise end with a brief note outside the tags."
)


_ROLL_FORMULA = (
    "Dice expression only. Encode the pool and modifiers from the basis. "
    "Write the number actually rolled before d. To select dice, put the number kept after kh (highest) "
    "or kl (lowest). A selector never adds dice. For example, to roll two and keep one, "
    "use 2d8kh1+2 or 2d8kl1+2. Check both counts before submitting."
)

# Both roll tools keep the private outcome in the Narrator's saved tool call. Only the public fields cross into play.
_DIRECT_ROLL_REASON = (
    "Optional. The table reads this before rolling. State only what the character or effect is attempting, "
    "using names and facts already known in the scene. Never preview what happens on success or failure, "
    "a hidden answer, or any undisclosed name, identity, secret or reaction. Put those in private_outcome. "
    "Leave this empty if the question itself would give something away."
)
_PRIVATE_OUTCOME = (
    "For your own adjudication only. Record what the possible results mean, including any hidden findings or "
    "consequences. After the roll, reveal only what the actual result lets the characters learn."
)
_REF_CITATION = re.compile(r"(?:[（(]\s*ref\s*[:：]|(?<![A-Za-z])ref\s*[:：]\s*\S)", re.IGNORECASE)


def _find_internal_path_leak(content: ModuleContent, text: str) -> str | None:
    """Detect internal module directory paths (containing '/') or explicit ref: citations in public roll text."""
    if not text or not text.strip():
        return None
    if m := _REF_CITATION.search(text):
        return m.group(0)
    paths = documents_by_path(content)
    folders: set[str] = set()
    for path in sorted((p for p in paths if "/" in p), key=len, reverse=True):
        if path in text:
            return path
        folders.add(path.split("/", 1)[0] + "/")
    for folder in sorted(folders, key=len, reverse=True):
        if folder in text:
            return folder
    return None


def _validate_public_roll_text(content: ModuleContent, field: str, text: str) -> None:
    if hit := _find_internal_path_leak(content, text):
        raise ValidationError(
            f"Public roll {field} must not include internal document paths or citations ({hit!r}). "
            "Use only player-visible mechanics and scene facts; keep source references and hidden details "
            "in private_outcome."
        )


def _validate_roll_formula(formula: str) -> None:
    """Validate dice notation and reject degenerate keep selectors (such as 1d20kl1 or 2d20kh2)."""
    for term in parse_formula(formula):
        if term.sides and term.keep and term.kept >= term.count:
            sel = f"k{term.keep}{term.kept}"
            raise ValidationError(
                f"Formula {formula!r} uses {sel} on {term.count} die/dice, which drops nothing. "
                f"Roll more dice than you keep (for example 2d{term.sides}k{term.keep}1) or omit {sel}."
            )


class RollSpec(BaseModel):
    """One check of a roll handoff, for an on-scene seated character whoever controls it."""

    model_config = ConfigDict(extra="forbid")

    seat: str = Field(description="The on-scene seated character who rolls.")
    formula: str = Field(description=_ROLL_FORMULA)
    reason: str = Field(
        default="",
        description=(
            "Optional. The table reads this before rolling. State only what the player is attempting or trying to "
            "learn, in terms they already know. Never preview what happens on success or failure, a hidden answer, "
            "or anyone's reaction. Put those in private_outcome. Leave this empty if the question itself would "
            "give something away."
        ),
    )
    private_outcome: str = Field(default="", description=_PRIVATE_OUTCOME, exclude=True)
    basis: str = Field(
        description=(
            "Public calculation. The player sees this before rolling. State only the roller's own modifiers, "
            "naming each situational modifier applied and the scene fact that triggers it. Use neutral labels for "
            "anything unrevealed. Never expose source text, document titles, hidden enemy or object stats (defenses, "
            "HP, resistances, vulnerabilities), undiscovered traps or hazards, untriggered alternate branches or "
            "targets, undisclosed names, identities, reactions or consequences. Keep hidden facts in private_outcome."
        )
    )
    target: int | None = Field(
        default=None,
        description=(
            "The number to compare the total with: the module's own target when one of its checks matches this "
            "situation, otherwise one set from the rules. Omit it only when no fixed number decides the check."
        ),
    )
    comparator: RollComparator = Field(default=">=", description="How the total is compared with the target.")


@dataclass(frozen=True)
class Handoff:
    """Who holds the floor after a Narrator beat; it takes effect together with the beat's narration."""

    kind: HandoffKind
    speakers: tuple[Speaker, ...] = ()
    rolls: tuple[RollAction, ...] = ()
    outcome: str = ""

    def without(self, gone: Collection[SeatId]) -> Handoff | None:
        """The handoff once these seats left the scene; None when nobody it named remains.

        Unseated figures have no presence, so they keep their lines.
        """
        if self.kind == "end":
            return self
        kept = replace(
            self,
            speakers=tuple(a for a in self.speakers if not (isinstance(a, SpeakAction) and a.seat_id in gone)),
            rolls=tuple(r for r in self.rolls if r.seat_id not in gone),
        )
        return kept if kept.speakers or kept.rolls else None


def documents_by_path(content: ModuleContent) -> dict[str, Entity]:
    """Module documents by directory path."""
    dirs = document_paths(content.file_tree)
    return {"/".join((*dirs.get(e.id, ()), e.name)): e for e in content.play_entities}


def _search_note(found: Search, doc_type: str | None) -> str:
    """What to do with a search that came back empty, loose or cut short."""
    if not found.results:
        filtered = ", or drop the doc_type filter" if doc_type else ""
        return f"Nothing matches. Try a name, an alias or fewer words{filtered}."
    notes = []
    if found.partial:
        notes.append("No document has every word of the query; these have some of them.")
    if found.more:
        notes.append("More documents match; add words or filter by doc_type to narrow them.")
    return " ".join(notes)


async def private_records(tables: TableService, game_id: GameId, seat_id: SeatId) -> str:
    """A seat's own durable records: its notebook, the clues it can see and, for the GM, the Director brief.

    Clues are the reveals visible to the seat: those laid on the scene while it was present and those given to it
    privately, never another seat's private clue.
    """
    game = await tables.game_service.game(game_id)
    holder = await tables.game_service.seat(game_id, seat_id)
    names = {s.id: s.name for s in await tables.seats.for_game(game_id)}
    records: dict[str, object] = {}
    if holder.note:
        records["notebook"] = project_images_for_play(holder.note)
    if holder.role == "gm" and game.director_brief:
        records["director_brief"] = project_images_for_play(game.director_brief)
    clues = [
        {
            "to": "scene"
            if event.visibility.kind == "scene"
            else [names[i] for i in event.detail.shared if i in names],
            "title": event.detail.knowledge_title or "",
            "text": project_images_for_play(event.text),
        }
        for event in await tables.game_events.visible(game_id, holder.id, kinds=("reveal",))
    ]
    if clues:
        records["clues"] = clues
    return json.dumps(records, ensure_ascii=False) if records else ""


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
        doc_types: Sequence[str] = (),
    ) -> None:
        self.game, self.seat, self.content = game, seat, content
        self.tables, self.rules, self.transaction = tables, rules, transaction
        self.role: ToolRole = role or ("gm" if seat.role == "gm" else "seat")
        #: The keys of the game's document types in their fixed order: search_docs and list_docs advertise them as the
        #: values of doc_type and their argument models accept no other. Without keys doc_type stays an open string.
        self.doc_types = tuple(doc_types)
        self.start_seq = start_seq
        self.cursor = cursor
        self.occurrences: Counter[str] = Counter()
        #: The Narrator beat's one handoff, declared by the tool and applied when the narration is published.
        self.handoff_plan: Handoff | None = None
        #: Scene visibility when the beat began, preserved for closing narration/outcome if the beat ends play.
        self.start_visibility = visibility
        self.visibility = visibility

    def key(self, action: str, arguments: object) -> str:
        """The idempotency key of a tool effect that commits on its own while the turn runs.

        Every attempt at a turn starts from the same saved session, so it shares the cursor: an attempt that repeats
        a call finds what an interrupted one already committed. A saved turn moves the session's horizon past all of
        its events, so the next turn's cursor, and every key it derives, is new.
        """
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

    async def _cast_matches(self, name: str) -> tuple[list[Seat], list[Seat], dict[str, Entity]]:
        """The character seats, the ones a name refers to and the character documents it names, by path.

        A seat matches by its ID, name or alias, or by the path, name or alias of its character document.
        """
        cast = [s for s in await self.tables.seats.for_game(self.game.id) if s.role != "gm"]
        query = name.strip().casefold()
        documents = {
            path: doc
            for path, doc in documents_by_path(self.content).items()
            if doc.doc_type == "character" and query in {n.casefold() for n in (path, doc.name, *doc.aliases)}
        }
        seated = {s.entity_id: s for s in cast if s.entity_id}
        matches = {s.id: s for s in cast if query in {n.casefold() for n in (s.id, s.name, *s.aliases)}}
        matches |= {seated[doc.id].id: seated[doc.id] for doc in documents.values() if doc.id in seated}
        return cast, list(matches.values()), documents

    @staticmethod
    def _ambiguous_seat(given: str, cast: Sequence[Seat], matches: Sequence[Seat]) -> ValidationError:
        on_scene = ", ".join(s.name for s in cast if s.on_scene) or "nobody"
        off_scene = ", ".join(s.name for s in cast if not s.on_scene) or "nobody"
        shared = ", ".join(s.name for s in matches)
        return ValidationError(
            f"{given!r} matches more than one seated character ({shared}). Use one exact character name. "
            f"Seated characters on scene: {on_scene}; off scene: {off_scene}."
        )

    async def resolve_seat(self, name: str, use: SeatUse) -> Seat:
        """The one seated character a name refers to: a seat's ID, name or alias, or the path of its document.

        Any other name is rejected by what it actually is, with the way forward for this use: an unseated extra,
        a name several seats share, or nobody the table knows.
        """
        given = name.strip()
        cast, matches, found = await self._cast_matches(given)
        documents = list(found.values())
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise self._ambiguous_seat(given, cast, matches)
        on_scene = ", ".join(s.name for s in cast if s.on_scene) or "nobody"
        off_scene = ", ".join(s.name for s in cast if not s.on_scene) or "nobody"
        roster = f"Seated characters on scene: {on_scene}; off scene: {off_scene}."
        if documents:
            extra = documents[0].name if len(documents) == 1 else given
            raise ValidationError(
                f"{extra} is an unseated extra, not a seated character: it has no seat, so it takes no part in "
                f"scene membership, roll handoffs or private clues. {_EXTRA_RECOVERY[use]}"
            )
        raise ValidationError(
            f"No seated character is named {given!r}. {roster} Any other figure is an unseated extra. "
            f"{_EXTRA_RECOVERY[use]}"
        )

    async def resolve_speaker(self, name: str) -> tuple[Speaker, Seat | None]:
        """Who a name in a speak handoff gives the floor to, with the seat when a seated character speaks.

        A seated character, by its seat's ID, name or alias or its character document's path, name or alias, speaks
        for itself. Any other name is an unseated figure the GM voices in turn, labelled as written. A name or alias
        that one character alone carries shows that character's portrait; an explicit document path reads as the
        document's name instead, with its portrait when it is a character.
        """
        given = name.strip()
        if not given:
            raise ValidationError("Name each speaker: a seated character or a figure you voice.")
        query = given.casefold()
        gm = next((s for s in await self.tables.seats.for_game(self.game.id) if s.role == "gm"), None)
        if gm is not None and query in {n.casefold() for n in (gm.id, gm.name, *gm.aliases)}:
            raise ValidationError(
                f"{given!r} is you, the GM: the floor returns to you after the speakers anyway. Name only who speaks "
                "before your next beat."
            )
        cast, matches, _ = await self._cast_matches(given)
        if len(matches) == 1:
            return SpeakAction(seat_id=matches[0].id), matches[0]
        if matches:
            raise self._ambiguous_seat(given, cast, matches)
        if "/" in given and (
            doc := next((d for path, d in documents_by_path(self.content).items() if path.casefold() == query), None)
        ):
            return VoiceAction(name=doc.name, doc=doc.id if doc.doc_type == "character" else None), None
        return VoiceAction(name=given, doc=await self.tables.character_doc(self.game, given)), None

    @staticmethod
    def _require_on_scene(seats: Sequence[Seat]) -> None:
        """Refuse the floor to seated characters who are off scene, with the way to bring them in first."""
        away = list(dict.fromkeys(s.name for s in seats if not s.on_scene))
        if not away:
            return
        who = f"{away[0]} is a seated character" if len(away) == 1 else f"{', '.join(away)} are seated characters"
        raise ValidationError(
            f"{who} currently off scene, so the floor cannot go to them yet. If the fiction has them physically "
            f"present, call update_scene(add_members={away!r}) first and then call handoff again; otherwise hand "
            "the floor only to seats already on scene."
        )

    # ---------------------------------------------------------------- reading

    async def search_docs(
        self,
        deps: TurnDeps,
        query: Annotated[
            str,
            Field(
                description=(
                    "Words to find, in the language the material is written in: a name, an alias or what the text says."
                )
            ),
        ],
        doc_type: Annotated[
            str | None,
            Field(description="Keep only documents of one type; omit it to search every type."),
        ] = None,
    ) -> str:
        """Search everything this game can read at once: the adventure, its bound worlds and its rules.
        Results come best match first, each with the ref to pass to read_doc, the document's name, its doc_type
        and an excerpt to choose by. A world document the adventure rewrites appears once, as the adventure has it.
        """
        if not query.strip():
            raise ValidationError("Supply search words.")
        kind = doc_type.strip() if doc_type and doc_type.strip() else None
        found = await self.rules.search_docs(self.game, self.content, query, kind)
        payload: dict[str, object] = {
            "results": [
                {"ref": r.ref, "name": r.name, "doc_type": r.doc_type, "excerpt": r.excerpt} for r in found.results
            ]
        }
        if note := _search_note(found, kind):
            payload["note"] = note
        return json.dumps(payload, ensure_ascii=False)

    async def list_docs(
        self,
        deps: TurnDeps,
        doc_type: Annotated[
            str | None,
            Field(description="Keep only documents of one type; omit it to list every type."),
        ] = None,
        scope: Annotated[
            Scope | None,
            Field(
                description=(
                    "Keep one bound layer: module for the adventure's own documents, world for its bound worlds, "
                    "rule for the chapters of its bound rules. Omit it to list every layer, in that order."
                )
            ),
        ] = None,
        offset: Annotated[
            int, Field(ge=0, description="How many documents of the listing to skip: the next page starts here.")
        ] = 0,
        limit: Annotated[int, Field(ge=1, le=LIST_MAX, description="How many documents this page lists.")] = LIST_LIMIT,
    ) -> str:
        """Browse what this game can read, page by page in a fixed order: the adventure's documents as its author
        arranged them, then its bound worlds', then the chapters of its bound rules. Each item gives the ref to
        pass to read_doc, the document's name and doc_type, and seat for a seated character. With scope="module"
        it also shows a short summary where available. A world document the
        adventure rewrites appears once, as the adventure has it. total counts every document the filters keep;
        has_more says that the next page starts at offset plus limit.
        """
        kind = doc_type.strip() if doc_type and doc_type.strip() else None
        listing = await self.rules.list_docs(
            self.game, self.content, doc_type=kind, scope=scope, offset=offset, limit=limit
        )
        seated = {
            s.entity_id: s.role
            for s in await self.tables.seats.for_game(self.game.id)
            if s.entity_id and s.role != "gm"
        }
        summaries: dict[str, str] = {}
        if scope == "module":
            page = {item.doc_id for item in listing.items}
            summaries = {
                doc.id: " ".join(project_images_for_play(doc.summary).split())[:80]
                for doc in self.content.play_entities
                if doc.id in page and doc.summary.strip()
            }
        items = [
            {
                "ref": item.ref,
                **({"summary": summaries[item.doc_id]} if item.doc_id in summaries else {}),
                "name": item.name,
                "doc_type": item.doc_type,
                **({"seat": seated[item.doc_id]} if item.layer == "module" and item.doc_id in seated else {}),
            }
            for item in listing.items
        ]
        return json.dumps({"items": items, "total": listing.total, "has_more": listing.more}, ensure_ascii=False)

    async def read_doc(
        self,
        deps: TurnDeps,
        ref: Annotated[
            str,
            Field(
                description=(
                    "A ref from search_docs, a directory path, or a document's unique name or alias. It takes no "
                    "prefix."
                )
            ),
        ],
    ) -> str:
        """Read one frozen document of the adventure, its bound worlds or its rules.
        Returns its doc_type, summary, body, live attributes, has_avatar, image labels and, for a seated
        character, presence and controller.
        """
        game = await self.tables.game_service.game(self.game.id)
        chosen, doc = await self.tables.resolve_doc(game, ref)
        # Runtime values overlay module documents only; bound rule and world material reads as frozen.
        overlay = state_overlay(await self.tables.game_state.for_game(game.id)) if chosen.layer == "module" else {}
        payload: dict[str, object] = {
            "name": doc.name,
            "doc_type": chosen.doc_type,
            "has_avatar": bool(doc.avatar_ref),
            "summary": project_images_for_play(doc.summary),
            "attributes": live_attributes(doc, overlay),
            "body": project_images_for_play(doc.body_markdown),
        }
        if chosen.layer == "module" and doc.id == self.content.front_page_id:
            payload["is_front_page"] = True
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
        formula: Annotated[str, Field(description=_ROLL_FORMULA)],
        actor: Annotated[
            str,
            Field(
                description=(
                    "Public label for an unseated character or an effect. Use the name or description the players "
                    "know from the scene, including on subsequent rolls. Never reveal a private name from a document "
                    "or note."
                )
            ),
        ],
        reason: Annotated[str, Field(description=_DIRECT_ROLL_REASON)] = "",
        basis: Annotated[
            str,
            Field(
                description=(
                    "Public calculation using only the roller's modifiers and observable scene facts. Refer to people "
                    "and hazards by public labels. Omit document paths, hidden facts, hidden enemy or object stats "
                    "(defenses, HP, resistances, vulnerabilities), undiscovered traps, untriggered alternate targets, "
                    "private names or hidden consequences — keep those in private_outcome."
                )
            ),
        ] = "",
        target: Annotated[
            int | None, Field(description="The number to compare the total with, if the roll has one.")
        ] = None,
        comparator: Annotated[RollComparator, Field(description="How the total is compared with the target.")] = ">=",
        secret: Annotated[
            bool,
            Field(description="True rolls behind the screen: the table learns that you rolled, not what you rolled."),
        ] = False,
        private_outcome: Annotated[str, Field(description=_PRIVATE_OUTCOME, exclude=True)] = "",
    ) -> str:
        """Roll for an unseated actor, a hazard or a hidden check, and read the result before you narrate it.
        Seated characters roll their own checks, attacks and damage through a roll handoff — never roll a seated
        character's attack or damage with roll_dice by putting the target in actor.
        """
        _validate_roll_formula(formula)
        if not secret:
            _, matches, _ = await self._cast_matches(actor)
            if matches:
                raise ValidationError(f'{actor!r} is seated. Request an open roll with handoff(kind="roll").')
            _validate_public_roll_text(self.content, "actor", actor)
            _validate_public_roll_text(self.content, "reason", reason)
            _validate_public_roll_text(self.content, "basis", basis)
        # Rewording a private note on retry must not cause a second roll.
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

    async def calculate(
        self,
        deps: TurnDeps,
        code: Annotated[
            str,
            Field(
                description=(
                    "Plain Python that reads docs and rolls and calls set_doc(doc, key, value) for each change to "
                    "keep; its value is the final expression or result."
                )
            ),
        ],
        reason: Annotated[str, Field(description="What the calculation works out or changes, for the record.")],
    ) -> str:
        """Run Python over the live table. docs[ref] holds the live attributes of a module document, for reading; its
        path, unique name and aliases all name one dict. rolls holds the totals of past rolls, oldest first. Changing
        docs or rolls directly keeps nothing: call set_doc(doc, key, value) for every change to keep, where doc is a
        ref in docs, for example set_doc('Mara', 'hp', docs['Mara']['hp'] - 5). set_doc updates docs immediately.
        Any module document, including a character, can take undeclared runtime attributes such as coins,
        tax_paid or progress. None clears the runtime value back to the frozen attribute. At the end, every set_doc
        change is checked against the rule's attribute types, and either all of them are committed or none is. Pure
        modules such as math import normally. Never use random to roll dice or decide actions and checks on a
        player's behalf: delegate seated characters' checks via handoff(kind='roll') and use roll_dice for unseated
        characters, damage and hidden rolls. The result is the final expression or the variable result, and may be
        None. It is calculation output, not the saved document attributes. committed_edits lists each committed
        change with its doc, key, previous and value; note explains which changes are discarded.
        """
        key = self.key("calculate", [code, reason])
        calc, seq = await self.tables.prepare_calculation(self.game.id, code, reason)
        if not calc.edits and await self.tables.game_events.by_client_key(self.game.id, key) is None:
            # Scratch math changes nothing at the table, so it stays in the tool result and the trace. An interrupted
            # attempt that committed this call's edits is still found by its key, as every tool effect is.
            return json.dumps(
                {"result": calc.result, "committed_edits": [], "note": CALCULATION_RESULT_NOTE}, ensure_ascii=False
            )
        async with self.write():
            event = await self.tables.record_calculation(self.game.id, calc, expected_seq=seq, client_key=key)
        return json.dumps(
            {
                "result": event.detail.mechanics["result"],
                "committed_edits": event.detail.mechanics["committed_edits"],
                "note": CALCULATION_RESULT_NOTE,
            },
            ensure_ascii=False,
        )

    # ---------------------------------------------------------------- the stage

    def _scene_feedback(self, game: Game, entered: Sequence[str], left: Sequence[str], seats: Sequence[Seat]) -> str:
        parts = []
        if entered:
            parts.append(f"entered: {', '.join(entered)}")
        if left:
            parts.append(f"left: {', '.join(left)}")
        presence = f" ({'; '.join(parts)})" if parts else ""
        cast = [s for s in seats if s.role != "gm"]
        on = json.dumps([s.name for s in cast if s.on_scene], ensure_ascii=False)
        off = json.dumps([s.name for s in cast if not s.on_scene], ensure_ascii=False)
        presence += f" on_scene: {on}, off_scene: {off}."
        if left:
            presence += " Removed seats miss narration until they rejoin."
        doc = self.content.play_entity(game.scene.place) if game.scene.place is not None else None
        if doc is None:
            image = "selected" if game.scene.image is not None else "none"
            return f"Scene updated{presence} (place: none, image: {image})."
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
        image = "default" if doc.avatar_ref else "none"
        return f"Scene updated{presence} (place: {doc.name}, image: {image})."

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
            Field(
                description=(
                    "Actual location document path or name, not the title page. A new place sets its default image; "
                    "omitted/null keeps the place. Pass '' to clear both place and image in one call."
                )
            ),
        ] = None,
        image: Annotated[
            str | None,
            Field(
                description=(
                    "Visual backdrop override: an exact [image: label], 1-based index, or 'avatar' from the place "
                    "document. Omitted/null keeps the current image at the same place; pass '' to revert to the "
                    "default location image."
                )
            ),
        ] = None,
        add_members: Annotated[
            list[str] | None,
            Field(description="Seated characters who enter the scene; everyone else stays. Extras are never members."),
        ] = None,
        remove_members: Annotated[
            list[str] | None,
            Field(
                description=(
                    "Seated characters who leave the scene; everyone else stays. Extras are never members. "
                    "Removed seats miss this beat’s narration and outcome. When a departure closes play, keep its "
                    "participants on scene and narrate the departure in the ending."
                )
            ),
        ] = None,
        entry_cue: Annotated[
            str | None,
            Field(
                description=(
                    "Optional one-shot audible or sensory cue delivered ONLY to seats named in add_members "
                    "(requires add_members). State only what they just heard or perceived as they entered "
                    "(stated identity, warning, restraint or question), never earlier off-scene history, "
                    "private whispers, clues or inferred motives. Omit when nothing audible preceded entry."
                )
            ),
        ] = None,
    ) -> str:
        """Update the shared scene. The public title describes only what on-scene characters perceive.
        Use add_members and remove_members for the entrances and exits of seated characters, players and seated
        NPCs alike; presence changes alone add no heading. Unseated extras have no membership: narrate them.
        Entering seats cannot see events from before they joined: when a preceding public call, knock or sound
        reached them right before entry, pass what they actually heard in entry_cue (never whispers or off-scene
        history).
        Pass place='' to clear both visual fields at once; image='' alone restores the current place's default art.
        Repeating unchanged scene fields or membership publishes no scene event or update.
        """
        cue = entry_cue.strip() if isinstance(entry_cue, str) else ""
        if cue and not add_members:
            raise ValidationError("entry_cue requires add_members naming the seats entering the scene.")
        async with self.write():
            added = [await self.resolve_seat(s, "scene") for s in add_members or ()]
            removed = [await self.resolve_seat(s, "scene") for s in remove_members or ()]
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
            if cue and added:
                await self.tables.record_entry_cue(
                    self.game.id,
                    [s.id for s in added],
                    cue,
                    client_key=self.key("entry_cue", [[s.id for s in added], cue]),
                )
            self.visibility = await self.tables.scene_visibility(game)
            seats = await self.tables.seats.for_game(game.id)
        feedback = self._scene_feedback(game, [s.name for s in added], [s.name for s in removed], seats)
        if cue and added:
            feedback += f" Entry cue delivered to {', '.join(s.name for s in added)}."
        if self.handoff_plan is not None and removed:
            # A seat that left cannot hold the floor this beat's handoff gave it.
            self.handoff_plan = self.handoff_plan.without({s.id for s in removed})
            if self.handoff_plan is None:
                return f"{feedback} Everyone your handoff named has left the scene; call handoff again."
        return feedback

    async def give_clue(
        self,
        deps: TurnDeps,
        title: Annotated[str, Field(description="A short heading for the clue, as its readers see it.")] = "",
        text: Annotated[
            str,
            Field(
                description=(
                    "What the recipients read: only what this discovery reveals. Players never see the document's "
                    "own text, so write out here whatever they should learn, and add no named figure, secret or key "
                    "item that no document you have read places here."
                )
            ),
        ] = "",
        doc: Annotated[
            str | None,
            Field(
                description=(
                    "The frozen document a module clue comes from, by ref, path or name. It attributes the clue and "
                    "supplies its image."
                )
            ),
        ] = None,
        image: Annotated[
            str | None,
            Field(
                description=(
                    "Shows one image of doc, so it needs doc: an exact [image: label], a 1-based index, or "
                    "'avatar' when read_doc reports has_avatar."
                )
            ),
        ] = None,
        seats: Annotated[
            list[str] | None,
            Field(
                description=(
                    "The seated characters who alone receive the clue and each decide whether to share it, such as "
                    "the only one who could have found it; omit it to show the whole scene."
                )
            ),
        ] = None,
    ) -> str:
        """Reveal a clue, handout or illustration. A module clue comes from the document that holds it: read that
        document with read_doc, check that the fiction meets its discovery condition, then pass it as doc. Wait until
        the character actually discovers, reads or hears the information in play (for example, let a voiced NPC speak
        their confession before handing out a confession clue). Flavor you improvise, such as a mood, a smell or an
        ordinary object, needs no doc.
        """
        async with self.write():
            ids = [(await self.resolve_seat(s, "clue")).id for s in seats or ()]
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

    async def handoff(
        self,
        deps: TurnDeps,
        kind: Annotated[HandoffKind, Field(description="Who acts after this beat: speak, roll or end.")],
        speakers: Annotated[
            list[str] | None,
            Field(
                description=(
                    "For speak: who speaks next, in order. An on-scene seated character, player or seated NPC, "
                    "speaks for itself; any other name is a figure you voice in turn: an unseated module character "
                    "by its name or alias, or one you improvise by what the cast calls it."
                )
            ),
        ] = None,
        rolls: Annotated[
            list[RollSpec] | None,
            Field(description="For roll: every check this beat needs, in the order the seats roll."),
        ] = None,
        outcome: Annotated[
            str | None,
            Field(description="For end: the closing lines of the story, published after your final narration."),
        ] = None,
    ) -> str:
        """Hand the floor over. Call it exactly once per beat, before your final narration; it takes effect
        together with that narration, and a second call is rejected.
        speak: speakers take the floor in order; one seated character for an immediate decision you adjudicate
        next, two or three for a short discussion before your next ruling. An extra you name speaks in its own line
        when its turn comes, which you voice in a separate request; leave its words out of your narration.
        roll: every check this beat needs, in order. When the fiction matches a check the module sets, use its
        check and target as written; set them from the rules only when the module is silent. Know each roller's
        live attributes first (reusing cards already read in this session plus live_state). Each roller's controller,
        human or AI, rolls in turn, and you adjudicate all the results together in your next beat.
        end: play has reached its agreed conclusion. Your narration is the final scene and outcome its closing
        lines, both Markdown with a blank line between beats.
        """
        if self.handoff_plan is not None:
            raise ValidationError(
                f"This beat already hands the floor over ({self.handoff_plan.kind}). A beat has exactly one "
                "handoff, so it stands: finish with your narration."
            )
        given = {"speakers": bool(speakers), "rolls": bool(rolls), "outcome": bool(outcome and outcome.strip())}
        wanted = {"speak": "speakers", "roll": "rolls", "end": "outcome"}[kind]
        if extra := sorted(name for name, present in given.items() if present and name != wanted):
            raise ValidationError(
                f"A handoff of kind {kind} takes only {wanted}, not {', '.join(extra)}. "
                "Choose one of speak, roll or end for this beat."
            )
        if not given[wanted]:
            raise ValidationError(f"A handoff of kind {kind} needs {wanted}.")
        voiced: list[str] = []
        async with self.write():
            game = await self.tables.game_service.game(self.game.id)
            if kind == "speak":
                resolved = [await self.resolve_speaker(name) for name in speakers or ()]
                seated = {seat.id: seat for _, seat in resolved if seat is not None}
                self._require_on_scene(list(seated.values()))
                plan = Handoff(
                    kind="speak",
                    speakers=await self.tables.validate_speakers(game, [speaker for speaker, _ in resolved]),
                )
                names = [a.name if isinstance(a, VoiceAction) else seated[a.seat_id].name for a in plan.speakers]
                voiced = [a.name for a in plan.speakers if isinstance(a, VoiceAction)]
            elif kind == "roll":
                specs = rolls or []
                for spec in specs:
                    _validate_roll_formula(spec.formula)
                    _validate_public_roll_text(self.content, "reason", spec.reason)
                    _validate_public_roll_text(self.content, "basis", spec.basis)
                rollers = [await self.resolve_seat(spec.seat, "roll") for spec in specs]
                self._require_on_scene(rollers)
                checks = [
                    await self.tables.roll_action(
                        game,
                        roller.id,
                        spec.reason,
                        formula=spec.formula,
                        comparator=spec.comparator,
                        target=spec.target,
                        basis=spec.basis,
                    )
                    for spec, roller in zip(specs, rollers, strict=True)
                ]
                plan = Handoff(kind="roll", rolls=tuple(checks))
                names = [
                    f"{seat.name} (formula: {check.formula}, comparator: {check.comparator}, "
                    f"target: {check.target if check.target is not None else 'ungraded'})"
                    for seat, check in zip(rollers, checks, strict=True)
                ]
            else:
                closing = (outcome or "").strip()
                prose(closing)
                plan = Handoff(kind="end", outcome=closing)
                names = list[str]()
        self.handoff_plan = plan
        if kind == "speak":
            order = f"{', '.join(names)} will take the floor in this order once your narration is published."
            if voiced:
                order += (
                    f" You voice {', '.join(voiced)} in a separate turn. Do not write their dialogue or actions here, "
                    "even outside the tags. If you already wrote the narration, reply only with Done. Otherwise "
                    "finish this beat with the missing <narration> block."
                )
            return order
        if kind == "roll":
            return (
                f"These checks are requested in this order once your narration is published: {', '.join(names)}. "
                "Narrate up to the moment of uncertainty only; you adjudicate all the results in your next beat."
            )
        return "The game ends once your closing narration is published; the outcome follows it as the last lines."

    async def check_beat(self, *, narrated: bool) -> str | None:
        """Ask for what the Narrator's beat still lacks when it is about to finish: its public narration and handoff
        while seats could act.

        `narrated` tells whether the beat has written a <narration> block yet. Every block it wrote is published, so
        the request never asks for one again, and a handoff it still owes comes first.
        """
        game = await self.tables.game_service.game(self.game.id)
        if game.status != "active":
            return None
        handoff = self.handoff_plan is None and not game.waiting
        if handoff:
            seats = await self.tables.seats.for_game(self.game.id)
            handoff = any(s.role != "gm" and s.on_scene for s in seats)
        if handoff:
            return f"{HANDOFF_DUE} {NARRATED if narrated else NARRATE_AFTER_HANDOFF}"
        return None if narrated else NARRATION_DUE

    async def write_note(
        self,
        deps: TurnDeps,
        markdown: Annotated[
            str, Field(description="The complete new notebook in Markdown; it replaces everything in the old one.")
        ],
    ) -> str:
        """Replace your whole private Markdown notebook with this text, keeping what you still need from it."""
        async with self.write():
            await self.tables.write_note(self.game.id, self.seat.id, markdown)
        return "Notebook saved."

    async def notify_director(
        self,
        deps: TurnDeps,
        instruction: Annotated[
            str,
            Field(description="What you need prepared or reconsidered, and what in play calls for it."),
        ],
    ) -> str:
        """Ask your backstage self to refresh the Director brief, for example after the party leaves the plan.
        It runs in the background; keep playing this beat.
        """
        async with self.write():
            await self.tables.request_director(
                self.game.id, instruction, client_key=self.key("notify_director", instruction)
            )
        return "The Director will refresh the brief in the background. Continue the scene."

    def catalogue(self) -> tuple[LoopTool, ...]:
        if self.role == "director":
            functions = (self.search_docs, self.list_docs, self.read_doc)
        elif self.role == "gm":
            functions = (
                self.search_docs,
                self.list_docs,
                self.read_doc,
                self.roll_dice,
                self.calculate,
                self.update_scene,
                self.give_clue,
                self.handoff,
                self.write_note,
                self.notify_director,
            )
        else:
            # An AI seat speaks, acts or holds back in its reply, so its one tool keeps its notebook. Its current
            # notebook comes with each turn, so it has nothing to look up.
            functions = (self.write_note,)
        # The game's document types are the one enum of doc_type, so every catalogue of the game offers the same.
        doc_types = {"doc_type": self.doc_types}
        typed = (self.search_docs, self.list_docs)
        return tuple(define_tool(f, choices=doc_types if f in typed else None) for f in functions)


__all__ = [
    "Handoff",
    "HandoffKind",
    "RollSpec",
    "SeatUse",
    "Speaker",
    "ToolRole",
    "TurnTools",
    "documents_by_path",
    "private_records",
]
