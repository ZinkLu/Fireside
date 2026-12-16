"""Game creation, viewer projections and the next table beat."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import field
from typing import Literal

from fireside_docs.body_images import extract_body_asset_ids
from fireside_docs.table_ui import validate_xml
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError

from fireside_media.variants import image_view
from fireside_models.ids import (
    EntityId,
    GameId,
    MediaAssetId,
    ModuleId,
    ModuleVersionId,
    PrincipalId,
    SeatId,
    new_game_id,
    new_seat_id,
)
from fireside_models.media import ImageView
from fireside_models.module import ModuleContent, ModuleVersion
from fireside_models.play import (
    CardField,
    DocumentState,
    EventKind,
    EventPage,
    Game,
    GameEvent,
    GamePage,
    GameRecap,
    GameSummary,
    GameView,
    GmAction,
    GmDesk,
    ReadingProgress,
    RollAction,
    Scene,
    Seat,
    SeatDetail,
    SeatPlan,
    SeatPublic,
    SpeakAction,
    StateItem,
    Step,
    TableUiView,
    VoiceAction,
    WhisperThread,
)
from fireside_models.rule import RuleSnapshot
from fireside_models.world import Entity, TableUiMeta
from fireside_play.limits import MAX_GAME_TITLE_CHARS, MAX_GM_PERSONA_CHARS
from fireside_play.live import state_property
from fireside_play.recap import build_game_recap, render_transcript_markdown
from fireside_store.repos.games import (
    GameEventRepository,
    GameReadingCursorRepository,
    GameRepository,
    GameStateRepository,
    SeatRepository,
)
from fireside_store.repos.media import MediaAssetRepository
from fireside_store.repos.modules import ModuleVersionRepository
from fireside_store.repos.rules import RuleRepository
from fireside_store.repos.world import WorldRepository

logger = logging.getLogger(__name__)

STORY_EVENT_KINDS: tuple[EventKind, ...] = (
    "narration",
    "speech",
    "action",
    "roll",
    "state",
    "scene",
    "system",
    "calculation",
    "reveal",
)
#: What a seat publishes when it speaks at the head of the floor queue.
CONTRIBUTION_KINDS: tuple[EventKind, ...] = ("speech", "action")


def is_story_event(event: GameEvent) -> bool:
    """Story feed events: the main stage, including clues revealed publicly to the scene."""
    return event.kind in STORY_EVENT_KINDS and (event.kind != "reveal" or event.visibility.kind == "scene")


def _progress(last_read_seq: int, visible: Sequence[GameEvent]) -> ReadingProgress:
    return ReadingProgress(
        last_read_seq=last_read_seq,
        unread_count=sum(is_story_event(event) and event.seq > last_read_seq for event in visible),
    )


def gm_seat(seats: Sequence[Seat]) -> Seat:
    return next(seat for seat in seats if seat.role == "gm")


def judgment_due(game: Game, gm: Seat) -> bool:
    """Whether the Judge must rule on the last spoken turn before the next queued action proceeds.

    Only a World Interpreter table is judged, only after a seat spoke, and only while actions still wait behind the
    turn: an unseated figure queued next is judged for like a seat, so a turn addressed to it can run straight on to
    its line.
    """
    return gm.is_ai and game.channel.unjudged_seq > 0 and not isinstance(game.floor_head, GmAction)


class GameService(BaseService):
    clock: Clock
    games: GameRepository
    seats: SeatRepository
    game_events: GameEventRepository
    game_reading_cursors: GameReadingCursorRepository
    game_state: GameStateRepository
    module_versions: ModuleVersionRepository
    media_assets: MediaAssetRepository
    rule_snapshots: RuleRepository
    worlds: WorldRepository
    #: Immutable per frozen module version: document ID -> avatar asset ID.
    _version_avatars: dict[ModuleVersionId, dict[EntityId, str]] = field(default_factory=dict, init=False, repr=False)

    async def open(
        self,
        version_id: ModuleVersionId,
        *,
        title: str = "",
        plans: Sequence[SeatPlan] = (),
        gm_persona: str = "",
        client_key: str | None = None,
    ) -> Game:
        if client_key and (existing := await self.games.by_client_key(client_key)):
            return existing
        version = await self.module_versions.require(version_id)
        content = version.content
        rule = await self.rule_snapshots.get(content.rule_snapshot_id) if content.rule_snapshot_id else None
        if content.rules and (rule is None or rule.system != content.rules):
            raise ValidationError("Install the rule snapshot pinned by this module version.")
        clean_title = title.strip()
        if len(clean_title) > MAX_GAME_TITLE_CHARS:
            raise ValidationError(f"Game title must be at most {MAX_GAME_TITLE_CHARS} characters.")
        clean_persona = gm_persona.strip()
        if len(clean_persona) > MAX_GM_PERSONA_CHARS:
            raise ValidationError(f"Keep the GM persona within {MAX_GM_PERSONA_CHARS} characters.")
        now = self.clock.now()
        game = Game(
            id=new_game_id(),
            module_id=version.module_id,
            module_version_id=version.id,
            title=clean_title or content.title,
            rules=content.rules,
            rule_snapshot_id=rule.id if rule else None,
            gm_persona=clean_persona,
            client_key=client_key,
            created_at=now,
            updated_at=now,
        )
        await self.games.add(game)
        by_entity = {plan.entity_id: plan for plan in plans}
        gm_plan = by_entity.get(None, SeatPlan())
        await self.seats.add(
            Seat(
                id=new_seat_id(),
                game_id=game.id,
                role="gm",
                name="GM",
                occupant=gm_plan.occupant,
                model_id=gm_plan.model_id,
                created_at=now,
                updated_at=now,
            )
        )
        seated = content.seated
        if not seated:
            raise ValidationError("Assign a character before opening the game.")
        for order, (entity, seated_role) in enumerate(seated, start=1):
            plan = by_entity.get(entity.id, SeatPlan())
            role = plan.role if plan.role in ("player", "npc") else seated_role
            seat = Seat(
                id=new_seat_id(),
                game_id=game.id,
                entity_id=entity.id,
                name=entity.name,
                aliases=entity.aliases,
                role=role,
                summary=entity.summary,
                body_markdown=entity.body_markdown,
                on_scene=role == "player",
                sort_order=order,
                occupant=plan.occupant,
                model_id=plan.model_id,
                created_at=now,
                updated_at=now,
            )
            await self.seats.add(seat)
        return game

    async def game(self, game_id: GameId) -> Game:
        game = await self.games.get(game_id)
        if game is None:
            raise NotFound("game", game_id)
        return game

    async def seat(self, game_id: GameId, seat_id: SeatId) -> Seat:
        seat = await self.seats.get(seat_id)
        if seat is None or seat.game_id != game_id:
            raise NotFound("seat", seat_id)
        return seat

    async def seat_of(self, game_id: GameId, principal_id: PrincipalId) -> Seat | None:
        return next(
            (seat for seat in await self.seats.for_game(game_id) if seat.occupant.principal_id == principal_id), None
        )

    async def version(self, game: Game) -> ModuleVersion:
        return await self.module_versions.require(game.module_version_id)

    async def _summary(self, game: Game) -> GameSummary:
        seats = await self.seats.for_game(game.id)
        return GameSummary(
            id=game.id,
            module_id=game.module_id,
            title=game.title,
            status=game.status,
            seats=len(seats),
            events=await self.game_events.last_seq(game.id),
            gm_kind=gm_seat(seats).occupant.kind,
            created_at=game.created_at,
            updated_at=game.updated_at,
        )

    async def list(
        self,
        *,
        cursor: str | None = None,
        limit: int = 20,
        exclude_game_id: GameId | None = None,
    ) -> GamePage:
        page = await self.games.list(cursor=cursor, limit=limit, exclude_game_id=exclude_game_id)
        return GamePage(items=tuple([await self._summary(game) for game in page.items]), next_cursor=page.next_cursor)

    async def current(self) -> GameSummary | None:
        page = await self.games.list(status="active", limit=1)
        return await self._summary(page.items[0]) if page.items else None

    async def active_count(self) -> int:
        return await self.games.count_active()

    async def delete(self, game_id: GameId) -> None:
        await self.game(game_id)
        await self.games.delete(game_id)
        logger.info("game deleted id=%s", game_id)

    async def ensure_module_unused(self, module_id: ModuleId) -> None:
        "Check for active games before deleting a module."
        games = await self.games.for_module(module_id)
        if games:
            raise PreconditionFailed(
                ErrorCode.E_MODULE_IN_USE, f"The module is used by {len(games)} games.", {"games": len(games)}
            )

    async def _version_avatar_map(self, version_id: ModuleVersionId) -> dict[EntityId, str]:
        cached = self._version_avatars.get(version_id)
        if cached is not None:
            return cached
        version = await self.module_versions.require(version_id)
        mapping = {entity.id: entity.avatar_ref for entity in version.content.play_entities if entity.avatar_ref}
        if len(self._version_avatars) >= 256:
            self._version_avatars.pop(next(iter(self._version_avatars)))
        self._version_avatars[version_id] = mapping
        return mapping

    async def _asset_views(self, asset_ids: set[MediaAssetId]) -> dict[MediaAssetId, ImageView]:
        if not asset_ids:
            return {}
        assets = await self.media_assets.get_many(asset_ids)
        return {asset.id: view for asset in assets if (view := image_view(asset)) is not None}

    async def _cards(
        self, content: ModuleContent, rule: RuleSnapshot | None
    ) -> Sequence[tuple[str, dict[str, MediaAssetId]]]:
        ids = [source.snapshot_id for source in content.sources]
        worlds = await self.worlds.table_uis(ids)
        candidates = [
            *content.entities,
            *(worlds[sid] for sid in ids if sid in worlds),
            *(rule.documents if rule else ()),
        ]
        cards = []
        for doc in candidates:
            if doc.doc_type != "table_ui" or not isinstance(doc.meta, TableUiMeta) or doc.attributes or doc.avatar_ref:
                continue
            try:
                validate_xml(doc.body_markdown, doc.meta.assets, frozen=True)
            except ValidationError:
                continue
            cards.append((doc.body_markdown, {alias: MediaAssetId(ref) for alias, ref in doc.meta.assets.items()}))
        return cards

    async def _project_view_images(
        self,
        version_id: ModuleVersionId,
        *,
        known: Sequence[Seat],
        scene: Scene,
        visible: Sequence[GameEvent],
        detail_seats: Sequence[Seat],
        cards: Sequence[tuple[str, dict[str, MediaAssetId]]],
    ) -> tuple[
        dict[EntityId | MediaAssetId, ImageView], dict[SeatId, dict[MediaAssetId, ImageView]], TableUiView | None
    ]:
        wanted_docs: set[EntityId] = {s.entity_id for s in known if s.entity_id is not None}
        if scene.place is not None:
            wanted_docs.add(scene.place)
        wanted_docs.update(e.detail.doc for e in visible if e.detail.doc is not None)
        avatars = await self._version_avatar_map(version_id) if wanted_docs else {}
        doc_assets = {doc_id: MediaAssetId(aid) for doc_id in wanted_docs if (aid := avatars.get(doc_id))}
        dispatched: set[MediaAssetId] = {e.detail.image for e in visible if e.detail.image is not None}
        if scene.image is not None:
            dispatched.add(scene.image)
        seat_refs: dict[SeatId, set[MediaAssetId]] = {}
        for s in detail_seats:
            refs = {MediaAssetId(aid) for aid in extract_body_asset_ids(s.body_markdown)}
            if refs:
                seat_refs[s.id] = refs
        views = await self._asset_views(
            {ref for _, assets in cards for ref in assets.values()}
            | set(doc_assets.values())
            | dispatched
            | {aid for refs in seat_refs.values() for aid in refs}
        )
        images: dict[EntityId | MediaAssetId, ImageView] = {
            doc_id: view for doc_id, asset_id in doc_assets.items() if (view := views.get(asset_id))
        }
        for asset_id in dispatched:
            if (view := views.get(asset_id)) is not None:
                images[asset_id] = view
        by_seat = {sid: {aid: views[aid] for aid in refs if aid in views} for sid, refs in seat_refs.items()}
        for xml, assets in cards:
            if all(ref in views for ref in assets.values()):
                return (
                    images,
                    by_seat,
                    TableUiView(xml=xml, assets={alias: views[ref] for alias, ref in assets.items()}),
                )
        return images, by_seat, None

    async def view(
        self, game_id: GameId, seat: Seat | None, principal_id: PrincipalId | None = None, *, owner: bool = False
    ) -> GameView:
        """Project the table for one viewer; `owner` marks the workspace owner, who sees the GM persona in any seat."""
        game = await self.game(game_id)
        seats = tuple(await self.seats.for_game(game_id))
        gm = gm_seat(seats)
        privileged = seat is None or seat.role == "gm"
        # An away character knows neither the scene nor who is in it.
        present = seat is None or seat.role == "gm" or seat.on_scene
        scene = game.scene if present else Scene()
        viewer = seat.id if seat else None
        visible = await self.game_events.visible(game.id, viewer)
        rows = await self.game_state.for_game(game.id)
        content = (await self.version(game)).content
        known = [s for s in seats if privileged or s.role == "gm" or s.id == viewer or (present and s.on_scene)]
        known_ids = {s.id for s in known}
        detail_seats = [s for s in seats if s.role != "gm"] if privileged else ([seat] if seat is not None else [])
        if privileged and seat is not None and seat.role == "gm":
            detail_seats.append(seat)
        rule = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        images, seat_images, table_ui = await self._project_view_images(
            game.module_version_id,
            known=known,
            scene=scene,
            visible=visible,
            detail_seats=detail_seats,
            cards=await self._cards(content, rule),
        )
        desk = None
        if privileged:
            threads = []
            for target in seats:
                messages = tuple(e for e in visible if e.detail.whisper_seat_id == target.id)
                if messages:
                    threads.append(
                        WhisperThread(
                            seat_id=target.id, messages=messages, awaiting_gm=messages[-1].author_seat_id == target.id
                        )
                    )
            desk = GmDesk(
                seats=tuple(
                    _detail(game, s, content, rows, rule, seat_images.get(s.id)) for s in seats if s.role != "gm"
                ),
                documents=_document_states(game, content, seats, rows),
                threads=tuple(threads),
                notes=gm.note,
                director_brief=game.director_brief,
            )
        # The dock shows one floor: the roll at the head of the queue, and the speakers queued in order. While the
        # channel judge still owes its ruling, or the GM voices an unseated figure at the head, no seat holds the
        # floor, so no speaker is shown as waiting.
        head = game.floor_head
        judging = judgment_due(game, gm) or isinstance(head, VoiceAction)
        cursor = await self.game_reading_cursors.get(game_id, principal_id) if principal_id else None
        progress = _progress(cursor.last_read_seq if cursor else 0, visible)
        return GameView(
            table_ui=table_ui,
            id=game.id,
            module_id=game.module_id,
            module_version_id=game.module_version_id,
            title=game.title,
            rules_name=rule.title if rule else "",
            status=game.status,
            pace=game.pace,
            scene_title=scene.title,
            scene_time=scene.time,
            scene_place=scene.place,
            scene_image=scene.image,
            images=images,
            pending_roll=head.pending if isinstance(head, RollAction) and head.seat_id in known_ids else None,
            pending_speakers=tuple(
                action.seat_id
                for action in game.floor_queue
                if isinstance(action, SpeakAction) and action.seat_id in known_ids and not judging
            ),
            seats=tuple(_public(s) for s in known),
            my_seat_id=viewer,
            me=_detail(game, seat, content, rows, rule, seat_images.get(seat.id)) if seat else None,
            gm=desk,
            # A seated owner sees the persona chosen in the lobby but not the desk, so reading it spoils nothing.
            gm_persona=game.gm_persona if privileged or owner else None,
            last_seq=visible[-1].seq if visible else 0,
            last_read_seq=progress.last_read_seq,
            unread_count=progress.unread_count,
            has_pending_work=privileged and (await self.next_step(game_id)).kind != "none",
            created_at=game.created_at,
            updated_at=game.updated_at if privileged else visible[-1].created_at if visible else game.created_at,
        )

    async def events(
        self,
        game_id: GameId,
        seat: Seat | None,
        *,
        after_seq: int = 0,
        before_seq: int | None = None,
        limit: int = 200,
        channel: Literal["story", "private", "ooc"] = "story",
        principal_id: PrincipalId | None = None,
    ) -> EventPage:
        kinds: tuple[EventKind, ...] = (
            ("ooc",) if channel == "ooc" else ("whisper", "reveal") if channel == "private" else STORY_EVENT_KINDS
        )
        rows = await self.game_events.visible(
            game_id,
            seat.id if seat else None,
            after_seq=after_seq,
            before_seq=before_seq,
            kinds=kinds,
            # Public reveals belong to the story; private ones to the recipients' private channel.
            where=is_story_event if channel == "story" else _private_channel if channel == "private" else None,
            limit=limit + 1,
        )
        progress = (
            await self.reading_progress(game_id, principal_id, seat)
            if principal_id
            else _progress(0, await self.game_events.visible(game_id, seat.id if seat else None))
        )
        return EventPage(
            events=tuple(rows[-limit:]),
            has_more=len(rows) > limit,
            last_read_seq=progress.last_read_seq,
            unread_count=progress.unread_count,
        )

    async def reading_progress(self, game_id: GameId, principal_id: PrincipalId, seat: Seat | None) -> ReadingProgress:
        """Return durable progress and only the unread story events visible to this viewer."""
        await self.game(game_id)
        cursor = await self.game_reading_cursors.get(game_id, principal_id)
        visible = await self._story(game_id, seat)
        return _progress(cursor.last_read_seq if cursor else 0, visible)

    async def _story(self, game_id: GameId, seat: Seat | None) -> Sequence[GameEvent]:
        return await self.game_events.visible(
            game_id, seat.id if seat else None, kinds=STORY_EVENT_KINDS, where=is_story_event
        )

    async def commit_reading(
        self, game_id: GameId, principal_id: PrincipalId, seat: Seat | None, last_read_seq: int
    ) -> ReadingProgress:
        """Advance through a visible story event; hidden sequence numbers are not an oracle."""
        await self.game(game_id)
        current = await self.game_reading_cursors.get(game_id, principal_id)
        current_seq = current.last_read_seq if current else 0
        visible = await self._story(game_id, seat)
        if last_read_seq > current_seq:
            if last_read_seq not in {event.seq for event in visible}:
                raise ValidationError("Reading progress must name a story event visible to this viewer.")
            current_seq = (
                await self.game_reading_cursors.advance(game_id, principal_id, last_read_seq, self.clock.now())
            ).last_read_seq
        return _progress(current_seq, visible)

    async def catch_up_reading(self, game_id: GameId, principal_id: PrincipalId, seat: Seat | None) -> ReadingProgress:
        """Catch the author up through the latest visible story event after they post."""
        current = await self.game_reading_cursors.get(game_id, principal_id)
        current_seq = current.last_read_seq if current else 0
        visible = await self._story(game_id, seat)
        latest = visible[-1].seq if visible else 0
        if latest > current_seq:
            current_seq = (
                await self.game_reading_cursors.advance(game_id, principal_id, latest, self.clock.now())
            ).last_read_seq
        return _progress(current_seq, visible)

    async def _recap_inputs(
        self, game_id: GameId, seat: Seat | None
    ) -> tuple[Game, tuple[Seat, ...], Sequence[GameEvent], bool]:
        game = await self.game(game_id)
        seats = tuple(await self.seats.for_game(game_id))
        privileged = seat is None or seat.role == "gm"
        visible = await self.game_events.visible(game.id, seat.id if seat else None)
        return game, seats, visible, privileged

    async def recap(self, game_id: GameId, seat: Seat | None) -> GameRecap:
        """Aggregate complete viewer-scoped game stats across all visible events."""
        game, seats, visible, privileged = await self._recap_inputs(game_id, seat)
        return build_game_recap(game, seats, visible, privileged=privileged)

    async def transcript(self, game_id: GameId, seat: Seat | None) -> tuple[str, str]:
        """Generate the complete viewer-scoped Markdown transcript and return (title, markdown)."""
        game, seats, visible, privileged = await self._recap_inputs(game_id, seat)
        recap = build_game_recap(game, seats, visible, privileged=privileged)
        return game.title, render_transcript_markdown(game, seats, visible, recap)

    async def next_step(self, game_id: GameId) -> Step:
        """The next deterministic main-stage step, read off the head of the floor queue.

        Nothing is due while the game is over or paused, or while a human holds the head: a human seat owes the
        action, or a human GM holds the floor. With the `gm` sentinel at the head the Narrator takes its beat. After a
        seat spoke while others still wait, the Judge rules before the next action, whoever owes it. The Narrator then
        voices an unseated figure at the head, and an AI seat rolls or speaks.
        """
        game = await self.game(game_id)
        head = game.floor_head
        if head is None or game.pace == "paused":
            return Step()
        seats = await self.seats.for_game(game_id)
        gm = gm_seat(seats)
        if isinstance(head, GmAction):
            return Step(kind="gm", seat_id=gm.id) if gm.is_ai else Step()
        if judgment_due(game, gm):
            return Step(kind="judge", seat_id=gm.id)
        if isinstance(head, VoiceAction):
            # Only the Narrator forks its session to voice the figure; a human GM holds the floor and calls on others.
            return Step(kind="voice", seat_id=gm.id) if gm.is_ai else Step()
        seat = next((s for s in seats if s.id == head.seat_id), None)
        if seat is None or not seat.is_ai:
            return Step()
        return Step(kind="roll" if isinstance(head, RollAction) else "seat", seat_id=seat.id)


def _private_channel(event: GameEvent) -> bool:
    return event.kind == "whisper" or (event.kind == "reveal" and event.visibility.kind != "scene")


def _live_rows(game: Game, doc: Entity, rows: Sequence[StateItem]) -> tuple[StateItem, ...]:
    """A document's live attributes as state items: frozen values overlaid by runtime values."""
    runtime = {i.key: i for i in rows if i.doc_key == doc.id}
    frozen = [
        runtime.pop(key, None)
        or StateItem(game_id=game.id, doc_key=doc.id, key=key, value=value, updated_at=game.created_at)
        for key, value in doc.attributes.items()
    ]
    return (*frozen, *runtime.values())


def _document_states(
    game: Game, content: ModuleContent, seats: Sequence[Seat], rows: Sequence[StateItem]
) -> tuple[DocumentState, ...]:
    """Unseated module documents that changed at this table, with their live attributes.

    Only module documents hold runtime attributes, as in calculate's docs and read_doc; rows an earlier build stored
    under a bound rule or world document, or as shared game state under no document, are not listed.
    """
    seated = {s.entity_id or s.id for s in seats}
    keys = dict.fromkeys(EntityId(i.doc_key) for i in rows if i.doc_key and i.doc_key not in seated)
    docs = [doc for key in keys if (doc := content.play_entity(key)) is not None]
    return tuple(DocumentState(doc_key=doc.id, name=doc.name, state=_live_rows(game, doc, rows)) for doc in docs)


def _public(s: Seat) -> SeatPublic:
    return SeatPublic(
        id=s.id,
        role=s.role,
        name=s.name,
        entity_id=s.entity_id,
        occupant_kind=s.occupant.kind,
        occupant_name=s.occupant.display_name,
        waiting_for_player=not s.is_ai and s.occupant.principal_id is None,
        on_scene=s.on_scene,
        model_id=s.model_id,
    )


def _detail(
    game: Game,
    s: Seat,
    content: ModuleContent,
    rows: Sequence[StateItem],
    rule: RuleSnapshot | None,
    images: dict[MediaAssetId, ImageView] | None = None,
) -> SeatDetail:
    doc = content.play_entity(s.entity_id) if s.entity_id else None
    if doc is not None:
        state = _live_rows(game, doc, rows)
    else:
        # A seat without a character document keeps the runtime values migrated under its seat ID.
        state = tuple(i for i in rows if i.doc_key == (s.entity_id or s.id))
    fields = []
    aliases = {}
    if doc:
        for row in state:
            if prop := state_property(rule, doc, row.key):
                fields.append(CardField(key=row.key, group=prop.group, kind=prop.kind))
                for alias in (prop.key, *prop.aliases):
                    if alias != row.key:
                        aliases[alias] = row.key
    return SeatDetail(
        state_fields=tuple(fields),
        state_aliases=aliases,
        seat_id=s.id,
        name=s.name,
        role=s.role,
        entity_id=s.entity_id,
        summary=s.summary,
        body_markdown=s.body_markdown,
        note=s.note,
        state=state,
        images=images or {},
    )
