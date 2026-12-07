"""Game creation, viewer projections and the next table beat."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import field
from typing import TYPE_CHECKING, Literal

from fireside_docs.body_images import extract_body_asset_ids
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError

from fireside.media.variants import image_view
from fireside.models.ids import (
    EntityId,
    GameId,
    MediaAssetId,
    ModuleId,
    ModuleVersionId,
    PrincipalId,
    SeatId,
    new_game_id,
    new_knowledge_id,
    new_seat_id,
)
from fireside.models.media import ImageView
from fireside.models.module import ModuleVersion
from fireside.models.play import (
    EventKind,
    EventPage,
    Game,
    GameEvent,
    GamePage,
    GameRecap,
    GameSummary,
    GameView,
    GmDesk,
    KnowledgeBook,
    KnowledgeEntry,
    ReadingProgress,
    Scene,
    Seat,
    SeatDetail,
    SeatPlan,
    SeatPublic,
    StateItem,
    Step,
    WhisperThread,
)
from fireside.play.recap import build_game_recap, render_transcript_markdown
from fireside.store.repos.games import (
    GameEventRepository,
    GameReadingCursorRepository,
    GameRepository,
    GameStateRepository,
    KnowledgeRepository,
    SeatAgentSessionRepository,
    SeatRepository,
)
from fireside.store.repos.media import MediaAssetRepository
from fireside.store.repos.rules import RuleRepository

if TYPE_CHECKING:
    from fireside.module.service.modules import ModuleService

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
)


def _progress(last_read_seq: int, visible: Sequence[GameEvent]) -> ReadingProgress:
    return ReadingProgress(
        last_read_seq=last_read_seq,
        unread_count=sum(event.kind in STORY_EVENT_KINDS and event.seq > last_read_seq for event in visible),
    )


def gm_seat(seats: Sequence[Seat]) -> Seat:
    return next(seat for seat in seats if seat.role == "gm")


class GameService(BaseService):
    clock: Clock
    games: GameRepository
    seats: SeatRepository
    game_events: GameEventRepository
    game_reading_cursors: GameReadingCursorRepository
    game_knowledge: KnowledgeRepository
    game_state: GameStateRepository
    module_service: ModuleService
    media_assets: MediaAssetRepository
    rule_snapshots: RuleRepository
    seat_agent_sessions: SeatAgentSessionRepository
    #: Immutable per frozen module version: document ID -> avatar asset ID.
    _version_avatars: dict[ModuleVersionId, dict[EntityId, str]] = field(default_factory=dict, init=False, repr=False)

    async def open(
        self,
        version_id: ModuleVersionId,
        *,
        title: str = "",
        plans: Sequence[SeatPlan] = (),
        client_key: str | None = None,
    ) -> Game:
        if client_key and (existing := await self.games.by_client_key(client_key)):
            return existing
        version = await self.module_service.version(version_id)
        content = version.content
        rule = await self.rule_snapshots.get(content.rule_snapshot_id) if content.rule_snapshot_id else None
        if content.rules and (rule is None or rule.system != content.rules):
            raise ValidationError("Install the rule snapshot pinned by this module version.")
        now = self.clock.now()
        game = Game(
            id=new_game_id(),
            module_id=version.module_id,
            module_version_id=version.id,
            title=title.strip() or content.title,
            rules=content.rules,
            rule_snapshot_id=rule.id if rule else None,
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
            if entity.body_markdown:
                await self.game_knowledge.add(
                    KnowledgeEntry(
                        id=new_knowledge_id(),
                        game_id=game.id,
                        seat_id=seat.id,
                        title=entity.name,
                        source="self",
                        text=entity.body_markdown,
                        entity_id=entity.id,
                        created_at=now,
                        updated_at=now,
                    )
                )
            for key, value in entity.attributes.items():
                await self.game_state.put(
                    StateItem(game_id=game.id, seat_id=seat.id, key=key, value=value, updated_at=now)
                )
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
        return await self.module_service.version(game.module_version_id)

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
        version = await self.module_service.version(version_id)
        mapping = {entity.id: entity.avatar_ref for entity in version.content.entities if entity.avatar_ref}
        if len(self._version_avatars) >= 256:
            self._version_avatars.pop(next(iter(self._version_avatars)))
        self._version_avatars[version_id] = mapping
        return mapping

    async def _asset_views(self, asset_ids: set[MediaAssetId]) -> dict[MediaAssetId, ImageView]:
        if not asset_ids:
            return {}
        assets = await self.media_assets.get_many(asset_ids)
        return {asset.id: view for asset in assets if (view := image_view(asset)) is not None}

    async def _project_view_images(
        self,
        version_id: ModuleVersionId,
        *,
        known: Sequence[Seat],
        scene: Scene,
        visible: Sequence[GameEvent],
        detail_seats: Sequence[Seat],
    ) -> tuple[dict[EntityId | MediaAssetId, ImageView], dict[SeatId, dict[MediaAssetId, ImageView]]]:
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
            set(doc_assets.values()) | dispatched | {aid for refs in seat_refs.values() for aid in refs}
        )
        images: dict[EntityId | MediaAssetId, ImageView] = {
            doc_id: view for doc_id, asset_id in doc_assets.items() if (view := views.get(asset_id))
        }
        for asset_id in dispatched:
            if (view := views.get(asset_id)) is not None:
                images[asset_id] = view
        by_seat = {sid: {aid: views[aid] for aid in refs if aid in views} for sid, refs in seat_refs.items()}
        return images, by_seat

    async def view(self, game_id: GameId, seat: Seat | None, principal_id: PrincipalId | None = None) -> GameView:
        game = await self.game(game_id)
        seats = tuple(await self.seats.for_game(game_id))
        gm = gm_seat(seats)
        privileged = seat is None or seat.role == "gm"
        # An away character knows neither the scene nor who is in it.
        present = seat is None or seat.role == "gm" or seat.on_scene
        scene = game.scene if present else Scene()
        viewer = seat.id if seat else None
        visible = await self.game_events.visible(game.id, viewer)
        state = await self.game_state.for_game(game.id)
        known = [s for s in seats if privileged or s.role == "gm" or s.id == viewer or (present and s.on_scene)]
        known_ids = {s.id for s in known}
        detail_seats = [s for s in seats if s.role != "gm"] if privileged else ([seat] if seat is not None else [])
        if privileged and seat is not None and seat.role == "gm":
            detail_seats.append(seat)
        images, seat_images = await self._project_view_images(
            game.module_version_id, known=known, scene=scene, visible=visible, detail_seats=detail_seats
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
                seats=tuple(_detail(s, state, seat_images.get(s.id)) for s in seats if s.role != "gm"),
                game_state=tuple(i for i in state if i.seat_id is None),
                threads=tuple(threads),
                notes=gm.note,
                plan=game.plan,
            )
        waiting = game.pending_roll
        rule = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        cursor = await self.game_reading_cursors.get(game_id, principal_id) if principal_id else None
        progress = _progress(cursor.last_read_seq if cursor else 0, visible)
        return GameView(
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
            pending_roll=waiting if waiting and waiting.seat_id in known_ids else None,
            pending_speakers=tuple(i for i in game.pending_speakers if i in known_ids),
            seats=tuple(_public(s) for s in known),
            my_seat_id=viewer,
            me=_detail(seat, state, seat_images.get(seat.id)) if seat else None,
            gm=desk,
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
            ("ooc",)
            if channel == "ooc"
            else ("whisper", "reveal")
            if channel == "private"
            else ("narration", "speech", "action", "roll", "state", "scene", "system", "calculation")
        )
        rows = await self.game_events.visible(
            game_id, seat.id if seat else None, after_seq=after_seq, before_seq=before_seq, limit=limit + 1, kinds=kinds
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
        visible = await self.game_events.visible(game_id, seat.id if seat else None, kinds=STORY_EVENT_KINDS)
        return _progress(cursor.last_read_seq if cursor else 0, visible)

    async def commit_reading(
        self, game_id: GameId, principal_id: PrincipalId, seat: Seat | None, last_read_seq: int
    ) -> ReadingProgress:
        """Advance through a visible story event; hidden sequence numbers are not an oracle."""
        await self.game(game_id)
        current = await self.game_reading_cursors.get(game_id, principal_id)
        current_seq = current.last_read_seq if current else 0
        visible = await self.game_events.visible(game_id, seat.id if seat else None, kinds=STORY_EVENT_KINDS)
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
        visible = await self.game_events.visible(game_id, seat.id if seat else None, kinds=STORY_EVENT_KINDS)
        latest = visible[-1].seq if visible else 0
        if latest > current_seq:
            current_seq = (
                await self.game_reading_cursors.advance(game_id, principal_id, latest, self.clock.now())
            ).last_read_seq
        return _progress(current_seq, visible)

    async def _recap_inputs(
        self, game_id: GameId, seat: Seat | None
    ) -> tuple[Game, tuple[Seat, ...], Sequence[GameEvent], tuple[KnowledgeEntry, ...], bool]:
        game = await self.game(game_id)
        seats = tuple(await self.seats.for_game(game_id))
        privileged = seat is None or seat.role == "gm"
        viewer = seat.id if seat else None
        visible = await self.game_events.visible(game.id, viewer)
        knowledge_rows: list[KnowledgeEntry] = []
        if privileged:
            for member in seats:
                knowledge_rows.extend(await self.game_knowledge.for_seat(member.id))
        elif seat is not None:
            knowledge_rows.extend(await self.game_knowledge.for_seat(seat.id))
        revealed = tuple(entry for entry in knowledge_rows if entry.source == "revealed")
        return game, seats, visible, revealed, privileged

    async def recap(self, game_id: GameId, seat: Seat | None) -> GameRecap:
        """Aggregate complete viewer-scoped game stats across all visible events."""
        game, seats, visible, revealed, privileged = await self._recap_inputs(game_id, seat)
        return build_game_recap(game, seats, visible, revealed, privileged=privileged)

    async def transcript(self, game_id: GameId, seat: Seat | None) -> tuple[str, str]:
        """Generate the complete viewer-scoped Markdown transcript and return (title, markdown)."""
        game, seats, visible, revealed, privileged = await self._recap_inputs(game_id, seat)
        recap = build_game_recap(game, seats, visible, revealed, privileged=privileged)
        return game.title, render_transcript_markdown(game, seats, visible, recap)

    async def book(self, game_id: GameId, seat_id: SeatId) -> KnowledgeBook:
        await self.seat(game_id, seat_id)
        entries = tuple(await self.game_knowledge.for_seat(seat_id))
        refs = {MediaAssetId(aid) for entry in entries for aid in extract_body_asset_ids(entry.text)}
        return KnowledgeBook(seat_id=seat_id, entries=entries, images=await self._asset_views(refs))

    async def next_step(self, game_id: GameId, *, force: bool = False) -> Step:
        game = await self.game(game_id)
        if game.status != "active" or game.pace == "paused":
            return Step()
        seats = await self.seats.for_game(game_id)
        gm = gm_seat(seats)
        by_id = {s.id: s for s in seats}
        if game.pending_roll:
            roller = by_id[game.pending_roll.seat_id]
            return Step(kind="roll", seat_id=roller.id) if roller.is_ai else Step()
        session = await self.seat_agent_sessions.get(gm.id) if gm.is_ai else None
        fresh = (
            await self.game_events.visible(game_id, gm.id, after_seq=session.last_synced_seq if session else 0)
            if gm.is_ai
            else ()
        )
        if any(e.kind == "roll" and e.author_seat_id != gm.id for e in fresh):
            return Step(kind="gm", seat_id=gm.id)
        if game.pending_speakers:
            speaker = by_id[game.pending_speakers[0]]
            return Step(kind="seat", seat_id=speaker.id) if speaker.is_ai else Step()
        if not gm.is_ai:
            return Step()
        if (
            force
            or session is None
            or any(e.author_seat_id != gm.id and e.kind in ("speech", "action", "roll", "whisper") for e in fresh)
        ):
            return Step(kind="gm", seat_id=gm.id)
        return Step()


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


def _detail(s: Seat, state: Sequence[StateItem], images: dict[MediaAssetId, ImageView] | None = None) -> SeatDetail:
    return SeatDetail(
        seat_id=s.id,
        name=s.name,
        role=s.role,
        entity_id=s.entity_id,
        summary=s.summary,
        body_markdown=s.body_markdown,
        note=s.note,
        state=tuple(i for i in state if i.seat_id == s.id),
        images=images or {},
    )
