"""HTTP table actions and role-filtered views."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from fireside_calc import MAX_CODE_CHARS
from fireside_docs.body_images import extract_body_asset_ids
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError, VisibilityDenied
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from fireside.models.access import Principal
from fireside.models.ids import EntityId, GameId, MediaAssetId, ModuleId, ModuleVersionId, SeatId
from fireside.models.media import ImageView
from fireside.models.play import (
    EventPage,
    GameEvent,
    GamePace,
    GamePage,
    GameRecap,
    GameSummary,
    GameView,
    Occupant,
    ReadingProgress,
    RollComparator,
    Seat,
    SeatPlan,
    SeatRole,
)
from fireside.models.world import Entity, LibraryEntry, TreeNode, WorldSource
from fireside.play.limits import (
    MAX_ACTOR_NAME_CHARS,
    MAX_CALC_REASON_CHARS,
    MAX_CLUE_TITLE_CHARS,
    MAX_DIRECTOR_INSTRUCTION_CHARS,
    MAX_GAME_TITLE_CHARS,
    MAX_GM_PERSONA_CHARS,
    MAX_NOTE_CHARS,
    MAX_PROSE_CHARS,
    MAX_ROLL_BASIS_CHARS,
    MAX_ROLL_REASON_CHARS,
    MAX_SCENE_FIELD_CHARS,
    MAX_STATE_KEY_CHARS,
)
from fireside.play.recap import transcript_filenames
from fireside.play.service.games import gm_seat
from fireside.play.service.table import user_key
from fireside.samples.covers import SampleCoverCatalog
from fireside.samples.play import list_play_samples
from fireside.server.container import ServerContainer
from fireside.server.deps import (
    current_principal,
    game_service,
    get_container,
    media_image_service,
    module_service,
    owner_only,
    read,
    rule_tool_service,
    sample_service,
    seat_of,
    table_service,
    write,
)
from fireside.server.dto import body_images, extended
from fireside.server.game_worker import PUBLIC_TURN_ERROR, WorkingPhase
from fireside.server.routers.modules import ModuleFrontPageOut, ModuleVersionOut, card_cover, module_front_page
from fireside.store.orm.session import close_current_session

if TYPE_CHECKING:
    from fireside.media.service.images import MediaImageService
    from fireside.module.service.modules import ModuleService
    from fireside.play.service.games import GameService
    from fireside.play.service.rule_tools import RuleToolService
    from fireside.play.service.table import TableService
    from fireside.samples.service.installs import SampleService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["games"])


class GameDetail(GameView):
    """Game state visible to this viewer and its current worker status."""

    busy: bool
    #: AI seat currently running.
    working_seat_id: SeatId | None
    #: What the AI is doing: preparing (the Director reads ahead), thinking, or narrating (text is arriving).
    working_phase: WorkingPhase | None
    #: Previous AI turn error. Continuing retries that turn.
    error: str | None


@dataclass(frozen=True)
class TableView:
    principal: Principal
    seat: Seat | None

    @property
    def is_gm(self) -> bool:
        return self.seat is None or self.seat.role == "gm"

    def require_gm(self) -> None:
        if self.seat is None or self.seat.role != "gm":
            raise VisibilityDenied("The human GM controls this action.")

    def require_inspection(self) -> None:
        if not self.is_gm:
            raise VisibilityDenied("Only the GM and observing owner can inspect this material.")

    @asynccontextmanager
    async def write(self, c: ServerContainer, game_id: GameId, *, advance: bool = False) -> AsyncGenerator[None, None]:
        async with write(c):
            current = await seat_of(c, self.principal, game_id)
            if (current.id if current else None) != (self.seat.id if self.seat else None):
                raise VisibilityDenied("The seat controller changed.")
            before = await c.repos.game_events.last_seq(game_id) if advance else None
            yield
            advanced = before is not None and await c.repos.game_events.last_seq(game_id) > before
        if advanced:
            c.games.kick(game_id)

    def own_seat(self) -> Seat:
        if self.seat is None:
            raise ValidationError("Take a seat first.")
        return self.seat

    def target(self, seat_id: SeatId | None) -> SeatId:
        """Resolve the permitted target seat."""
        if self.is_gm:
            if seat_id is None:
                raise ValidationError("Select a seat.")
            return seat_id
        own = self.own_seat()
        if seat_id is not None and seat_id != own.id:
            raise VisibilityDenied("You control only your own seat.")
        return own.id


async def table_view(
    game_id: GameId, c: ServerContainer = Depends(get_container), principal: Principal = Depends(current_principal)
) -> TableView:
    return TableView(principal, await seat_of(c, principal, game_id))


@dataclass(frozen=True)
class _WorkerActivity:
    busy: bool
    actor: SeatId | None
    phase: WorkingPhase | None

    @classmethod
    def sample(cls, c: ServerContainer, game_id: GameId) -> _WorkerActivity:
        return cls(c.games.busy(game_id), c.games.working_seat(game_id), c.games.working_phase(game_id))

    def visible_to(self, seat: Seat | None, known: frozenset[SeatId]) -> bool:
        # A seated player sees the worker only when the actor is a seat they already know (the GM,
        # themselves, or a character present in their scene); away/off-scene actors stay hidden.
        return self.busy and (seat is None or seat.role == "gm" or self.actor in known)


async def _detail(c: ServerContainer, games: GameService, game_id: GameId, principal: Principal) -> GameDetail:
    # A dependency may have opened a read snapshot before the worker committed. Resolve both
    # controller and view from a fresh snapshot bracketed by synchronous worker observations.
    await close_current_session()
    before = _WorkerActivity.sample(c, game_id)
    seat = await seat_of(c, principal, game_id)
    view = await games.view(game_id, seat, principal.id, owner=principal.is_owner)
    after = _WorkerActivity.sample(c, game_id)
    known = frozenset(s.id for s in view.seats)
    active = next((activity for activity in (after, before) if activity.visible_to(seat, known)), None)
    privileged = seat is None or seat.role == "gm"
    if privileged:
        error = c.games.error(game_id)
    else:
        # Players only learn that a turn they could see failed, and only through sanitized copy.
        failed = c.games.failed_seat(game_id)
        error = PUBLIC_TURN_ERROR if (c.games.error(game_id) and failed is not None and failed in known) else None
    # Backstage preparation while the main stage is idle is shown to the GM side only.
    phase = active.phase if active else (after.phase if privileged else None)
    return extended(
        GameDetail,
        view,
        busy=active is not None,
        working_seat_id=active.actor if active else None,
        working_phase=phase,
        error=error,
    )


async def _kicked(c: ServerContainer, games: GameService, game_id: GameId, table: TableView) -> GameDetail:
    """Advance one beat and return the updated view."""
    c.games.kick(game_id)
    return await _detail(c, games, game_id, table.principal)


@asynccontextmanager
async def _floor_turn(c: ServerContainer, game_id: GameId) -> AsyncGenerator[None, None]:
    """A seat's speak or pass at the head of the floor queue.

    While the channel judge still owes its ruling the seat is turned away. The worker normally rules at once;
    kicking it here lets a ruling that was interrupted, for example by a restart, finish before the seat retries.
    """
    try:
        yield
    except DomainError as exc:
        if exc.code == ErrorCode.E_NOT_YOUR_TURN:
            c.games.kick(game_id)
        raise


class ModuleCardOut(BaseModel):
    id: ModuleId
    title: str
    seed: str
    cover: ImageView | None = Field(description="The module cover image, if configured")
    #: Requirements remaining before a playable version can be saved.
    missing: tuple[str, ...]
    latest_version: ModuleVersionOut | None


class SampleOut(BaseModel):
    name: str
    title: str
    description: str
    license_note: str
    cover: ImageView | None = Field(description="The bundled sample cover image, if configured")
    module_id: ModuleId | None
    module_version_id: ModuleVersionId | None


class LibraryOut(BaseModel):
    modules: list[ModuleCardOut]
    games: GamePage
    current_game: GameSummary | None
    active_game_count: int
    samples: list[SampleOut]


class LobbySeatOut(BaseModel):
    entity_id: EntityId
    name: str
    aliases: tuple[str, ...] = ()
    summary: str
    role: SeatRole
    avatar: ImageView | None = Field(description="The character portrait, if it has one")


class LobbyOut(ModuleFrontPageOut):
    version: ModuleVersionOut
    seats: list[LobbySeatOut]


class SeatPlanIn(BaseModel):
    """Set the controller and optional model for a seat."""

    entity_id: EntityId | None = None
    role: SeatRole | None = None
    occupant: Literal["ai", "me", "open"] = "ai"
    model_id: str | None = None


class GameIn(BaseModel):
    title: str = Field(default="", max_length=MAX_GAME_TITLE_CHARS)
    seats: list[SeatPlanIn] = Field(default_factory=list)
    gm_persona: str = Field(
        default="",
        max_length=MAX_GM_PERSONA_CHARS,
        description="How the GM speaks and runs the table; empty uses the default.",
    )
    client_key: str | None = Field(default=None, max_length=64, description="Idempotency key for game creation.")


@router.get("/play/library", operation_id="play_library", dependencies=[Depends(owner_only)])
async def library(
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    games: GameService = Depends(game_service),
    sample_svc: SampleService = Depends(sample_service),
    images: MediaImageService = Depends(media_image_service),
) -> LibraryOut:
    specs = await asyncio.to_thread(list_play_samples)
    sample_covers = await c.resolve(SampleCoverCatalog)
    async with read(c):
        module_list = await modules.list()
        cards: list[ModuleCardOut] = []
        for module in module_list:
            missing, latest = await modules.card(module)
            if latest:
                title, card = await modules.published_card(latest.id)
            else:
                title = module.title
                _, card = await modules.draft_front_page(module)
            views = await images.views((card.cover_ref,)) if card.cover_ref else {}
            cards.append(
                ModuleCardOut(
                    id=module.id,
                    title=title,
                    seed=card.description,
                    cover=card_cover(card, views),
                    missing=missing,
                    latest_version=ModuleVersionOut.of(latest) if latest else None,
                )
            )
        samples: list[SampleOut] = []
        for spec in specs:
            installed = await sample_svc.current(spec.name)
            if installed:
                title, card = await modules.published_card(installed.module_version_id, legacy_catalog=spec.description)
                views = await images.views((card.cover_ref,)) if card.cover_ref else {}
                sample_cover = card_cover(card, views)
                description = card.description
            else:
                title, description = spec.title, spec.description
                sample_cover = (
                    await asyncio.to_thread(sample_covers.view_for_sample, spec.name) if spec.cover_ref else None
                )
            samples.append(
                SampleOut(
                    name=spec.name,
                    title=title,
                    description=description,
                    license_note=spec.license_note,
                    cover=sample_cover,
                    module_id=installed.module_id if installed else None,
                    module_version_id=installed.module_version_id if installed else None,
                )
            )
        current = await games.current()
        return LibraryOut(
            modules=cards,
            samples=samples,
            current_game=current,
            active_game_count=await games.active_count(),
            games=await games.list(exclude_game_id=current.id if current else None),
        )


@router.post("/play/samples/{name}", status_code=201, operation_id="play_install_sample")
async def install_sample(
    name: str,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    sample_svc: SampleService = Depends(sample_service),
    images: MediaImageService = Depends(media_image_service),
    _: Principal = Depends(owner_only),
) -> SampleOut:
    installed = await sample_svc.install(name)
    spec = next(spec for spec in await asyncio.to_thread(list_play_samples) if spec.name == name)
    async with read(c):
        title, card = await modules.published_card(installed.module_version_id, legacy_catalog=spec.description)
        views = await images.views((card.cover_ref,)) if card.cover_ref else {}
    return SampleOut(
        name=spec.name,
        title=title,
        description=card.description,
        license_note=spec.license_note,
        cover=card_cover(card, views),
        module_id=installed.module_id,
        module_version_id=installed.module_version_id,
    )


@router.get("/module-versions/{version_id}/lobby", operation_id="play_lobby", dependencies=[Depends(owner_only)])
async def lobby(
    version_id: ModuleVersionId,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    images: MediaImageService = Depends(media_image_service),
) -> LobbyOut:
    """Present public character summaries before a game starts."""
    async with read(c):
        version = await modules.version(version_id)
        content = version.content
        seated = content.seated
        card = content.front_page_card
        if card is None:
            _, card = await modules.published_card(version.id)
        opening = await module_front_page(c, images, content.title, content.introduction, card)
        avatars = await images.views(entity.avatar_ref for entity, _ in seated if entity.avatar_ref)
    seats = [
        LobbySeatOut(
            entity_id=entity.id,
            name=entity.name,
            aliases=entity.aliases,
            summary=entity.summary,
            role=role,
            avatar=avatars.get(entity.avatar_ref) if entity.avatar_ref else None,
        )
        for entity, role in seated
    ]
    return extended(
        LobbyOut,
        opening,
        version=ModuleVersionOut.of(version),
        seats=seats,
    )


def _plans(body: GameIn, principal: Principal) -> list[SeatPlan]:
    if sum(1 for seat in body.seats if seat.occupant == "me") > 1:
        raise ValidationError("A person can occupy one seat per game.")
    return [
        SeatPlan(
            entity_id=seat.entity_id,
            role=seat.role,
            model_id=seat.model_id,
            occupant=_occupant(seat.occupant, principal),
        )
        for seat in body.seats
    ]


def _occupant(kind: Literal["ai", "me", "open"], principal: Principal) -> Occupant:
    if kind == "me":
        return Occupant(kind="human", principal_id=principal.id, display_name=principal.display_name)
    return Occupant(kind="human") if kind == "open" else Occupant()


@router.post("/module-versions/{version_id}/games", status_code=201, operation_id="play_open")
async def open_game(
    version_id: ModuleVersionId,
    body: GameIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    principal: Principal = Depends(owner_only),
) -> GameDetail:
    for seat in body.seats:
        if seat.model_id:
            c.gateway.require_tool_model(seat.model_id)  # AI seats run on tools; refuse a tool-less model upfront.
    key = user_key(principal.id, body.client_key, f"open:{version_id}")
    async with write(c):
        existing = await c.repos.games.by_client_key(key) if key else None
        game = await games.open(
            version_id,
            title=body.title,
            plans=_plans(body, principal),
            gm_persona=body.gm_persona,
            client_key=key,
        )
    if existing is None:
        c.games.kick(game.id)
    return await _detail(c, games, game.id, principal)


@router.get("/games", operation_id="games_list", dependencies=[Depends(owner_only)])
async def list_games(
    cursor: str | None = Query(default=None, max_length=512),
    limit: int = Query(default=20, ge=1, le=100),
    exclude_game_id: GameId | None = None,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
) -> GamePage:
    async with read(c):
        return await games.list(cursor=cursor, limit=limit, exclude_game_id=exclude_game_id)


@router.get("/games/{game_id}", operation_id="games_get")
async def get_game(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    principal: Principal = Depends(current_principal),
) -> GameDetail:
    return await _detail(c, games, game_id, principal)


@router.delete("/games/{game_id}", status_code=204, operation_id="games_delete", dependencies=[Depends(owner_only)])
async def delete_game(
    game_id: GameId, c: ServerContainer = Depends(get_container), games: GameService = Depends(game_service)
) -> Response:
    c.games.cancel(game_id)
    async with write(c):
        await games.delete(game_id)
    c.games.cancel(game_id)
    return Response(status_code=204)


@router.get("/games/{game_id}/events", operation_id="games_events")
async def list_events(
    game_id: GameId,
    after_seq: int = Query(default=0, ge=0),
    before_seq: int | None = Query(default=None, ge=1),
    limit: int = Query(default=200, ge=1, le=500),
    channel: Literal["story", "private", "ooc"] = "story",
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    table: TableView = Depends(table_view),
) -> EventPage:
    async with read(c):
        return await games.events(
            game_id,
            table.seat,
            after_seq=after_seq,
            before_seq=before_seq,
            limit=limit,
            channel=channel,
            principal_id=table.principal.id,
        )


class ReadingCursorIn(BaseModel):
    last_read_seq: int = Field(ge=0)


@router.put("/games/{game_id}/reading-cursor", operation_id="games_reading_cursor_commit")
async def commit_reading_cursor(
    game_id: GameId,
    body: ReadingCursorIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    table: TableView = Depends(table_view),
) -> ReadingProgress:
    """Commit this authenticated viewer's progress through a visible story event."""
    async with table.write(c, game_id):
        return await games.commit_reading(game_id, table.principal.id, table.seat, body.last_read_seq)


@router.get("/games/{game_id}/recap", operation_id="games_recap")
async def recap(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    table: TableView = Depends(table_view),
) -> GameRecap:
    """Return viewer-scoped full-history recap statistics for a game."""
    async with read(c):
        return await games.recap(game_id, table.seat)


@router.get(
    "/games/{game_id}/transcript",
    operation_id="games_transcript",
    response_class=Response,
    responses={
        200: {
            "description": "Viewer-scoped complete Markdown transcript.",
            "content": {"text/markdown": {"schema": {"type": "string"}}},
        }
    },
)
async def transcript(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    table: TableView = Depends(table_view),
) -> Response:
    """Export the complete viewer-scoped Markdown transcript as a downloadable attachment."""
    async with read(c):
        title, markdown = await games.transcript(game_id, table.seat)
    ascii_name, utf8_name = transcript_filenames(title)
    return Response(
        content=markdown.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(utf8_name)}"},
    )


class PostIn(BaseModel):
    speech: str = Field(default="", max_length=MAX_PROSE_CHARS)
    action: str = Field(default="", max_length=MAX_PROSE_CHARS)
    kind: Literal["story", "ooc"] = "story"
    client_key: str | None = Field(default=None, max_length=64)


class WhisperIn(BaseModel):
    seat_id: SeatId | None = None
    text: str = Field(min_length=1, max_length=MAX_PROSE_CHARS)
    client_key: str | None = Field(default=None, max_length=64)


class RollIn(BaseModel):
    seat_id: SeatId | None = None
    client_key: str | None = Field(default=None, max_length=64)


@router.post("/games/{game_id}/posts", operation_id="games_post")
async def post(
    game_id: GameId,
    body: PostIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    async with _floor_turn(c, game_id), table.write(c, game_id, advance=body.kind == "story"):
        if body.kind == "ooc":
            await tables.table_talk(
                game_id,
                body.speech,
                sender=table.seat.id if table.seat else None,
                client_key=user_key(table.principal.id, body.client_key, "ooc"),
            )
        else:
            seat = table.own_seat()
            await tables.post(
                game_id,
                seat.id,
                speech=body.speech,
                action=body.action,
                client_key=user_key(seat.id, body.client_key, "post"),
            )
            await games.catch_up_reading(game_id, table.principal.id, seat)
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/whispers", operation_id="games_whisper")
async def whisper(
    game_id: GameId,
    body: WhisperIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameEvent:
    """Send a private message to the target seat. Private messages never advance the main stage."""
    seat_id = table.target(body.seat_id)
    table.own_seat()
    sender = gm_seat(await c.repos.seats.for_game(game_id)).id if table.is_gm else seat_id
    async with table.write(c, game_id):
        event = await tables.whisper(
            game_id, seat_id, body.text, sender=sender, client_key=user_key(sender, body.client_key, "whisper")
        )
    return event


@router.post("/games/{game_id}/rolls", operation_id="games_roll")
async def roll(
    game_id: GameId,
    body: RollIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    async with table.write(c, game_id, advance=True):
        roller = table.own_seat().id
        if body.seat_id is not None and body.seat_id != roller:
            raise VisibilityDenied("Only the roller can fulfill this request.")
        await tables.roll(game_id, roller, client_key=user_key(roller, body.client_key, "roll"))
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/pass", operation_id="games_pass")
async def pass_turn(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    """Pass only the caller's speaking opportunity, then let whoever holds the floor next act."""
    seat = table.own_seat()
    async with _floor_turn(c, game_id), table.write(c, game_id):
        await tables.pass_turn(game_id, seat.id)
    return await _kicked(c, games, game_id, table)


@router.post("/games/{game_id}/continue", operation_id="games_continue")
async def resume(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    """Resume or retry eligible AI work without passing a human speaker or reading queued beats."""
    return await _kicked(c, games, game_id, table)


# ------------------------------------------------------------------ GM
class NarrationIn(BaseModel):
    text: str = Field(default="", max_length=MAX_PROSE_CHARS)
    doc: str | None = Field(default=None, max_length=240)
    image: str | None = Field(default=None, max_length=240)
    source_snapshot_id: str | None = Field(default=None, max_length=120)
    client_key: str | None = Field(default=None, max_length=64)


class NpcLineIn(BaseModel):
    """Speech and action for an unseated character."""

    name: str = Field(min_length=1, max_length=MAX_ACTOR_NAME_CHARS)
    speech: str = Field(default="", max_length=MAX_PROSE_CHARS)
    action: str = Field(default="", max_length=MAX_PROSE_CHARS)
    client_key: str | None = Field(default=None, max_length=64)


class SceneIn(BaseModel):
    title: str | None = Field(default=None, max_length=MAX_SCENE_FIELD_CHARS)
    time: str | None = Field(default=None, max_length=MAX_SCENE_FIELD_CHARS)
    place: str | None = Field(default=None, max_length=240)
    image: str | None = Field(default=None, max_length=240)
    source_snapshot_id: str | None = Field(default=None, max_length=120)
    members: list[SeatId] | None = Field(default=None, description="Every character seat on scene after the change.")
    add_members: list[SeatId] = Field(default_factory=list, max_length=20, description="Seats entering the scene.")
    remove_members: list[SeatId] = Field(default_factory=list, max_length=20, description="Seats leaving the scene.")
    client_key: str | None = Field(default=None, max_length=64)


class PaceIn(BaseModel):
    pace: GamePace


class CallIn(BaseModel):
    seat_ids: list[SeatId] = Field(min_length=1, max_length=20)


class RollRequestIn(BaseModel):
    seat_id: SeatId
    reason: str = Field(min_length=1, max_length=MAX_ROLL_REASON_CHARS)
    formula: str = Field(min_length=1, max_length=80)
    comparator: RollComparator = ">="
    target: int | None = None
    basis: str = Field(
        default="", max_length=MAX_ROLL_BASIS_CHARS, description="How the formula and target were derived."
    )
    client_key: str | None = Field(default=None, max_length=64)


class RevealIn(BaseModel):
    """A clue: public to the scene without seats, otherwise private to exactly those seats."""

    # An unknown recipient field must fail rather than silently turn a private clue public.
    model_config = ConfigDict(extra="forbid")

    seats: list[SeatId] = Field(default_factory=list, max_length=8, description="Recipients; empty shows the scene.")
    title: str = Field(default="", max_length=MAX_CLUE_TITLE_CHARS)
    text: str = Field(default="", max_length=MAX_PROSE_CHARS)
    doc: str | None = Field(default=None, max_length=240)
    image: str | None = Field(default=None, max_length=240)
    source_snapshot_id: str | None = Field(default=None, max_length=120)
    client_key: str | None = Field(default=None, max_length=64)


class StateIn(BaseModel):
    """A runtime value: a document attribute when `doc` or `seat_id` names one, otherwise shared state.

    A null value clears the runtime override and restores the frozen attribute.
    """

    doc: str | None = Field(default=None, max_length=240, description="Document path, name or ID.")
    seat_id: SeatId | None = Field(default=None, description="Shorthand for the seat's character document.")
    key: str = Field(min_length=1, max_length=MAX_STATE_KEY_CHARS)
    value: JsonValue


class GmNotesIn(BaseModel):
    """The GM's scratchpad."""

    notes: str | None = Field(default=None, max_length=MAX_NOTE_CHARS)


class GmPersonaIn(BaseModel):
    persona: str = Field(
        max_length=MAX_GM_PERSONA_CHARS, description="How the GM speaks and runs the table; empty uses the default."
    )


class DirectorRequestIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=MAX_DIRECTOR_INSTRUCTION_CHARS)
    client_key: str | None = Field(default=None, max_length=64)


class OccupantIn(BaseModel):
    occupant: Literal["ai", "me", "open"]


class BookEntryOut(BaseModel):
    doc_type: str
    attributes: dict[str, JsonValue]
    id: EntityId
    name: str
    aliases: tuple[str, ...]
    summary: str
    body_markdown: str
    has_image: bool = False
    has_avatar: bool = False


class ModuleBookOut(BaseModel):
    """Module documents available to the GM."""

    title: str
    seed: str
    entries: list[BookEntryOut]
    file_tree: tuple[TreeNode, ...]
    core_markdown: str
    world_sources: tuple[WorldSource, ...]
    has_rule_snapshot: bool
    images: dict[MediaAssetId, ImageView] = Field(default_factory=dict)


class SourceDocumentOut(Entity):
    """A pinned world document returned to an authorized reader with its scoped body images."""

    images: dict[MediaAssetId, ImageView] = Field(default_factory=dict)


@router.post("/games/{game_id}/narration", operation_id="games_narrate")
async def narrate(
    game_id: GameId,
    body: NarrationIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    gm_id = gm_seat(await c.repos.seats.for_game(game_id)).id
    async with table.write(c, game_id, advance=True):
        await tables.narrate(
            game_id,
            body.text,
            doc=body.doc,
            image=body.image,
            source_snapshot_id=body.source_snapshot_id,
            client_key=user_key(gm_id, body.client_key, "narrate"),
        )
        await games.catch_up_reading(game_id, table.principal.id, table.seat)
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/npc-lines", operation_id="games_npc_line")
async def npc_line(
    game_id: GameId,
    body: NpcLineIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    gm_id = gm_seat(await c.repos.seats.for_game(game_id)).id
    async with table.write(c, game_id, advance=True):
        await tables.speak_as(
            game_id,
            body.name,
            speech=body.speech,
            action=body.action,
            client_key=user_key(gm_id, body.client_key, "npc"),
        )
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/scene", operation_id="games_scene")
async def set_scene(
    game_id: GameId,
    body: SceneIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    gm_id = gm_seat(await c.repos.seats.for_game(game_id)).id
    async with table.write(c, game_id):
        kwargs: dict[str, object] = {
            "title": body.title,
            "time": body.time,
            "source_snapshot_id": body.source_snapshot_id,
            "members": body.members,
            "add_members": body.add_members,
            "remove_members": body.remove_members,
            "client_key": user_key(gm_id, body.client_key, "scene"),
        }
        if "place" in body.model_fields_set:
            kwargs["place"] = body.place
        if "image" in body.model_fields_set:
            kwargs["image"] = body.image
        await tables.set_scene(
            game_id,
            **kwargs,  # pyrefly: ignore[bad-argument-type]
        )
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/pace", operation_id="games_pace")
async def set_pace(
    game_id: GameId,
    body: PaceIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    async with table.write(c, game_id):
        await tables.set_pace(game_id, body.pace)
    if body.pace == "paused":
        # Pausing is the brake on AI chains: in-flight turns, the Director and compaction stop now.
        c.games.cancel(game_id)
        return await _detail(c, games, game_id, table.principal)
    return await _kicked(c, games, game_id, table)


@router.post("/games/{game_id}/call", operation_id="games_call")
async def call_on(
    game_id: GameId,
    body: CallIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    async with table.write(c, game_id):
        await tables.call_on(game_id, body.seat_ids)
    return await _kicked(c, games, game_id, table)


@router.post("/games/{game_id}/roll-requests", operation_id="games_request_roll")
async def request_roll(
    game_id: GameId,
    body: RollRequestIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    gm_id = gm_seat(await c.repos.seats.for_game(game_id)).id
    async with table.write(c, game_id, advance=True):
        await tables.request_roll(
            game_id,
            body.seat_id,
            body.reason,
            target=body.target,
            formula=body.formula,
            comparator=body.comparator,
            basis=body.basis,
            client_key=user_key(gm_id, body.client_key, "roll-request"),
        )
    return await _detail(c, games, game_id, table.principal)


@router.delete("/games/{game_id}/roll-requests", operation_id="games_cancel_roll")
async def cancel_roll(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    """Cancel the roll request at the front of the floor queue; whoever holds the floor next then acts."""
    table.require_gm()
    async with table.write(c, game_id, advance=True):
        await tables.cancel_roll(game_id)
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/reveals", status_code=201, operation_id="games_reveal")
async def reveal(
    game_id: GameId,
    body: RevealIn,
    c: ServerContainer = Depends(get_container),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameEvent:
    table.require_gm()
    gm_id = gm_seat(await c.repos.seats.for_game(game_id)).id
    async with table.write(c, game_id):
        return await tables.reveal(
            game_id,
            seats=body.seats,
            title=body.title,
            text=body.text,
            doc=body.doc,
            image=body.image,
            source_snapshot_id=body.source_snapshot_id,
            client_key=user_key(gm_id, body.client_key, "reveal"),
        )


@router.post("/games/{game_id}/state", operation_id="games_state")
async def set_state(
    game_id: GameId,
    body: StateIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    async with table.write(c, game_id):
        doc = body.doc
        if body.seat_id is not None:
            seat = await games.seat(game_id, body.seat_id)
            if seat.entity_id is None:
                raise ValidationError("This seat has no character document.")
            doc = seat.entity_id
        await tables.set_state(game_id, doc, body.key, body.value)
    return await _detail(c, games, game_id, table.principal)


@router.put("/games/{game_id}/gm-notes", operation_id="games_gm_notes")
async def save_gm_notes(
    game_id: GameId,
    body: GmNotesIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    """Save the GM's scratchpad. The director brief belongs to the backstage Director and is read-only here."""
    table.require_gm()
    async with table.write(c, game_id):
        if body.notes is not None:
            await tables.write_note(game_id, table.own_seat().id, body.notes)
    return await _detail(c, games, game_id, table.principal)


@router.put("/games/{game_id}/gm-persona", operation_id="games_gm_persona")
async def save_gm_persona(
    game_id: GameId,
    body: GmPersonaIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    """Set the persona shared by the front-stage GM and the backstage Director."""
    if not table.principal.is_owner:
        table.require_gm()
    async with table.write(c, game_id):
        await tables.set_gm_persona(game_id, body.persona)
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/director-requests", operation_id="games_request_director")
async def request_director(
    game_id: GameId,
    body: DirectorRequestIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    """Ask the backstage Director to refresh the brief; with a human GM its brief is advice only."""
    table.require_gm()
    gm_id = table.own_seat().id
    async with table.write(c, game_id):
        await tables.request_director(
            game_id, body.instruction, client_key=user_key(gm_id, body.client_key, "director")
        )
    c.games.prepare(game_id)
    return await _detail(c, games, game_id, table.principal)


@router.post("/games/{game_id}/end", operation_id="games_end")
async def end_game(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    table.require_gm()
    async with table.write(c, game_id):
        await tables.end(game_id)
    return await _detail(c, games, game_id, table.principal)


@router.get("/games/{game_id}/book", operation_id="games_book")
async def module_book(
    game_id: GameId,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    table: TableView = Depends(table_view),
    rules: RuleToolService = Depends(rule_tool_service),
) -> ModuleBookOut:
    table.require_inspection()
    async with read(c):
        game = await games.game(game_id)
        content = (await games.version(game)).content
        snapshot = await rules.snapshot(game_id) if game.rule_snapshot_id else None
        core = snapshot.core_markdown if snapshot else ""
        imgs = await body_images(c.repos.media_assets, *(e.body_markdown for e in content.entities), core)
    return ModuleBookOut(
        file_tree=content.file_tree,
        core_markdown=core,
        world_sources=content.sources,
        has_rule_snapshot=snapshot is not None,
        title=content.title,
        seed=content.seed,
        images=imgs,
        entries=[
            BookEntryOut(
                doc_type=e.doc_type,
                attributes=e.attributes,
                id=e.id,
                name=e.name,
                aliases=e.aliases,
                summary=e.summary,
                body_markdown=e.body_markdown,
                has_image=bool(e.avatar_ref or extract_body_asset_ids(e.body_markdown)),
                has_avatar=bool(e.avatar_ref),
            )
            for e in content.entities
        ],
    )


@router.get("/games/{game_id}/world-documents", operation_id="game_search_world")
async def search_world_documents(
    game_id: GameId,
    q: str,
    c: ServerContainer = Depends(get_container),
    table: TableView = Depends(table_view),
    rules: RuleToolService = Depends(rule_tool_service),
) -> list[LibraryEntry]:
    table.require_inspection()
    async with read(c):
        return await rules.search_world(game_id, q)


@router.get("/games/{game_id}/world-documents/{snapshot_id}/{document_id}", operation_id="game_read_world")
async def read_world_document(
    game_id: GameId,
    snapshot_id: str,
    document_id: EntityId,
    c: ServerContainer = Depends(get_container),
    table: TableView = Depends(table_view),
    rules: RuleToolService = Depends(rule_tool_service),
) -> SourceDocumentOut:
    table.require_inspection()
    async with read(c):
        doc = await rules.read_world(game_id, snapshot_id, document_id)
        imgs = await body_images(c.repos.media_assets, doc.body_markdown)
        return extended(SourceDocumentOut, doc, images=imgs)


class RuleTextOut(BaseModel):
    text: str
    images: dict[MediaAssetId, ImageView] = Field(default_factory=dict)


class CalculateIn(BaseModel):
    code: str = Field(min_length=1, max_length=MAX_CODE_CHARS)
    reason: str = Field(default="", max_length=MAX_CALC_REASON_CHARS)
    secret: bool = True
    client_key: str = Field(min_length=1, max_length=64)


@router.post("/games/{game_id}/calculate", operation_id="games_calculate")
async def calculate(
    game_id: GameId,
    body: CalculateIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    """Evaluate a deterministic calculation."""
    table.require_gm()
    key = user_key(table.principal.id, body.client_key, "calculate")
    async with read(c) as repos:
        if await repos.game_events.by_client_key(game_id, key) is not None:
            return await _detail(c, games, game_id, table.principal)
        result, seq = await tables.prepare_calculation(game_id, body.code, body.reason)
    async with table.write(c, game_id, advance=True):
        await tables.record_calculation(game_id, result, client_key=key, expected_seq=seq, secret=body.secret)
    return await _detail(c, games, game_id, table.principal)


@router.get("/games/{game_id}/rules/search", operation_id="games_rules_search")
async def rules_search(
    game_id: GameId,
    q: str = Query(min_length=1, max_length=200),
    c: ServerContainer = Depends(get_container),
    rules: RuleToolService = Depends(rule_tool_service),
    table: TableView = Depends(table_view),
) -> RuleTextOut:
    """Search the bound rules."""
    table.require_inspection()
    async with read(c):
        return RuleTextOut(text=await rules.search(game_id, q))


@router.get("/games/{game_id}/rules/read", operation_id="games_rules_read")
async def rules_read(
    game_id: GameId,
    path: str = Query(min_length=1, max_length=1024),
    c: ServerContainer = Depends(get_container),
    rules: RuleToolService = Depends(rule_tool_service),
    table: TableView = Depends(table_view),
) -> RuleTextOut:
    """Read a document in the bound rules."""
    table.require_inspection()
    async with read(c):
        body = await rules.read(game_id, path)
        imgs = await body_images(c.repos.media_assets, body)
        return RuleTextOut(text=body, images=imgs)


@router.put("/games/{game_id}/seats/{seat_id}/occupant", operation_id="games_assign")
async def assign_seat(
    game_id: GameId,
    seat_id: SeatId,
    body: OccupantIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    principal: Principal = Depends(owner_only),
) -> GameDetail:
    """Assign a single controller to this seat."""
    occupant = _occupant(body.occupant, principal)
    previous = await c.repos.seats.get(seat_id)
    async with write(c):
        await tables.assign(game_id, seat_id, occupant)
        before = previous.occupant.principal_id if previous else None
        if before is not None and before != occupant.principal_id:
            from fireside.access.service.invites import InviteService

            await (await c.load(InviteService)).revoke_sessions(before)
    if previous is None or previous.occupant != occupant:
        c.games.on_seat_changed(game_id, seat_id)
    return await _detail(c, games, game_id, principal)


class ModelIn(BaseModel):
    model_id: str | None


@router.put("/games/{game_id}/seats/{seat_id}/model", operation_id="games_seat_model")
async def set_model(
    game_id: GameId,
    seat_id: SeatId,
    body: ModelIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    if not table.principal.is_owner:
        table.require_gm()
    if body.model_id:
        c.gateway.require_tool_model(body.model_id)  # AI seats run on tools; refuse a tool-less model upfront.
    previous = await c.repos.seats.get(seat_id)
    async with table.write(c, game_id):
        await tables.set_model(game_id, seat_id, body.model_id)
    if previous is None or previous.model_id != body.model_id:
        c.games.on_seat_changed(game_id, seat_id)
    return await _detail(c, games, game_id, table.principal)


class NotebookIn(BaseModel):
    markdown: str = Field(max_length=MAX_NOTE_CHARS)


@router.put("/games/{game_id}/seats/{seat_id}/note", operation_id="games_seat_note")
async def write_seat_note(
    game_id: GameId,
    seat_id: SeatId,
    body: NotebookIn,
    c: ServerContainer = Depends(get_container),
    games: GameService = Depends(game_service),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameDetail:
    if table.own_seat().id != seat_id:
        raise VisibilityDenied("Only the seat controller can edit this notebook.")
    async with table.write(c, game_id):
        await tables.write_note(game_id, seat_id, body.markdown)
    return await _detail(c, games, game_id, table.principal)


class GmRollIn(BaseModel):
    actor: str = Field(min_length=1, max_length=MAX_ACTOR_NAME_CHARS)
    formula: str = Field(min_length=1, max_length=80)
    comparator: RollComparator = ">="
    target: int | None = None
    secret: bool = False
    reason: str = Field(default="", max_length=MAX_ROLL_REASON_CHARS)
    basis: str = Field(
        default="", max_length=MAX_ROLL_BASIS_CHARS, description="How the formula and target were derived."
    )
    client_key: str | None = None


@router.post("/games/{game_id}/gm-rolls", operation_id="games_gm_roll")
async def gm_roll(
    game_id: GameId,
    body: GmRollIn,
    c: ServerContainer = Depends(get_container),
    tables: TableService = Depends(table_service),
    table: TableView = Depends(table_view),
) -> GameEvent:
    table.require_gm()
    async with table.write(c, game_id):
        return await tables.gm_roll(
            game_id,
            body.actor,
            body.reason,
            formula=body.formula,
            comparator=body.comparator,
            target=body.target,
            secret=body.secret,
            basis=body.basis,
            client_key=user_key(table.principal.id, body.client_key, "gm-roll"),
        )
