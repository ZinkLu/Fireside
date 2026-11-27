"""Game creation, viewer projections and the next table beat."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError

from fireside.store.repos.games import (
    SqlGameEventRepository,
    SqlGameRepository,
    SqlGameStateRepository,
    SqlKnowledgeRepository,
    SqlSeatAgentSessionRepository,
    SqlSeatRepository,
)
from fireside.store.repos.rules import SqlRuleRepository
from fireside_models.ids import (
    GameId,
    ModuleId,
    ModuleVersionId,
    PrincipalId,
    SeatId,
    new_game_id,
    new_knowledge_id,
    new_seat_id,
)
from fireside_models.module import ModuleVersion
from fireside_models.play import (
    EventKind,
    EventPage,
    Game,
    GamePage,
    GameSummary,
    GameView,
    GmDesk,
    KnowledgeBook,
    KnowledgeEntry,
    Scene,
    Seat,
    SeatDetail,
    SeatPlan,
    SeatPublic,
    StateItem,
    Step,
    WhisperThread,
)

if TYPE_CHECKING:
    from fireside.module.service.modules import ModuleService

logger = logging.getLogger(__name__)


def gm_seat(seats: Sequence[Seat]) -> Seat:
    return next(seat for seat in seats if seat.role == "gm")


class GameService(BaseService):
    clock: Clock
    games: SqlGameRepository
    seats: SqlSeatRepository
    game_events: SqlGameEventRepository
    game_knowledge: SqlKnowledgeRepository
    game_state: SqlGameStateRepository
    module_service: ModuleService
    rule_snapshots: SqlRuleRepository
    seat_agent_sessions: SqlSeatAgentSessionRepository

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
        if not content.cast:
            raise ValidationError("Assign a character before opening the game.")
        for order, member in enumerate(content.cast, start=1):
            entity = content.entity(member.entity_id)
            if entity is None or entity.doc_type != "character":
                raise ValidationError("A cast member must reference a character document.")
            plan = by_entity.get(entity.id, SeatPlan())
            role = plan.role if plan.role in ("player", "npc") else member.role
            seat = Seat(
                id=new_seat_id(),
                game_id=game.id,
                entity_id=entity.id,
                name=entity.name,
                aliases=entity.aliases,
                role=role,
                avatar_ref=entity.avatar_ref,
                summary=entity.summary,
                body_markdown=entity.body_markdown,
                goal=member.goal,
                scene_group="main" if role == "player" else None,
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

    async def view(self, game_id: GameId, seat: Seat | None) -> GameView:
        game = await self.game(game_id)
        seats = tuple(await self.seats.for_game(game_id))
        gm = gm_seat(seats)
        privileged = seat is None or seat.role == "gm"
        group = game.scene_group if privileged else seat.scene_group if seat else None
        scene = game.scenes.get(group, Scene()) if group else Scene()
        viewer = seat.id if seat else None
        visible = await self.game_events.visible(game.id, viewer)
        state = await self.game_state.for_game(game.id)
        known = [
            s for s in seats if privileged or s.role == "gm" or s.id == viewer or (group and s.scene_group == group)
        ]
        known_ids = {s.id for s in known}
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
                seats=tuple(_detail(s, state) for s in seats if s.role != "gm"),
                game_state=tuple(i for i in state if i.seat_id is None),
                threads=tuple(threads),
                notes=gm.note,
                plan=game.plan,
            )
        waiting = game.pending_roll
        rule = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        return GameView(
            id=game.id,
            module_id=game.module_id,
            module_version_id=game.module_version_id,
            title=game.title,
            rules_name=rule.title if rule else "",
            status=game.status,
            pace=game.pace,
            scene_group=group,
            scene_title=scene.title,
            scene_time=scene.time,
            pending_roll=waiting if waiting and waiting.seat_id in known_ids else None,
            pending_speakers=tuple(i for i in game.pending_speakers if i in known_ids),
            seats=tuple(_public(s) for s in known),
            my_seat_id=viewer,
            me=_detail(seat, state) if seat else None,
            gm=desk,
            last_seq=visible[-1].seq if visible else 0,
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
        return EventPage(events=tuple(rows[-limit:]), has_more=len(rows) > limit)

    async def book(self, game_id: GameId, seat_id: SeatId) -> KnowledgeBook:
        await self.seat(game_id, seat_id)
        return KnowledgeBook(seat_id=seat_id, entries=tuple(await self.game_knowledge.for_seat(seat_id)))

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
        avatar_ref=s.avatar_ref,
        occupant_kind=s.occupant.kind,
        occupant_name=s.occupant.display_name,
        waiting_for_player=not s.is_ai and s.occupant.principal_id is None,
        scene_group=s.scene_group,
        model_id=s.model_id,
    )


def _detail(s: Seat, state: Sequence[StateItem]) -> SeatDetail:
    return SeatDetail(
        seat_id=s.id,
        name=s.name,
        role=s.role,
        entity_id=s.entity_id,
        summary=s.summary,
        body_markdown=s.body_markdown,
        note=s.note,
        goal=s.goal,
        state=tuple(i for i in state if i.seat_id == s.id),
    )
