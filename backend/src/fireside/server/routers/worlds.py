"""World editing and forking."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, Depends, Response, WebSocket, WebSocketDisconnect
from fireside_kernel.errors import DomainError, NotFound, ValidationError
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from fireside.models.ids import EntityId, WorldId
from fireside.models.rule import RuleDocumentSchema
from fireside.models.world import (
    DocumentDirectoryEntry,
    DocumentMeta,
    DocumentSearchHit,
    EntityIn,
    TreeNode,
    World,
    WorldStats,
)
from fireside.server.container import ServerContainer
from fireside.server.deps import authenticate, entity_service, get_container, owner_only, read, world_service, write
from fireside.server.dto import EntityOut, body_images, entity_out_list, extended
from fireside.server.guards import host_allowed, origin_allowed
from fireside.server.realtime_protocol import RealtimeAuth
from fireside.store.orm.session import close_current_session
from fireside.world.prose import own_knowledge

if TYPE_CHECKING:
    from fireside.world.service.entities import EntityService
    from fireside.world.service.worlds import WorldService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["worlds"], dependencies=[Depends(owner_only)])


class WorldIn(BaseModel):
    name: str
    rules: str = ""
    description: str = ""


class WorldPatch(BaseModel):
    name: str | None = None
    rules: str | None = None
    description: str | None = None
    license_note: str | None = None
    file_tree: list[TreeNode] | None = None


class ForkIn(BaseModel):
    name: str = ""


class EntityPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_type: str | None = Field(default=None, max_length=64)
    expected_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    name: str | None = None
    aliases: list[str] | None = None
    summary: str | None = None
    # Authors can store arbitrary JSON values here.
    attributes: dict[str, JsonValue] | None = None
    avatar_ref: str | None = None
    clear_avatar: bool = False
    meta: DocumentMeta | None = None
    clear_meta: bool = False


class KnowledgePageOut(BaseModel):
    title: str
    source: Literal["world", "self"]
    text: str


class WorldDetail(World):
    stats: WorldStats


class WorldWorkspaceOut(WorldDetail):
    rule_schema: RuleDocumentSchema


async def _detail(c: ServerContainer, world: World) -> WorldDetail:
    return extended(WorldDetail, world, stats=await c.repos.worlds.stats(world.id))


@router.get("/worlds", operation_id="worlds_list")
async def list_worlds(c: ServerContainer = Depends(get_container)) -> list[WorldDetail]:
    async with read(c) as u:
        return [await _detail(c, world) for world in await u.worlds.list()]


@router.post("/worlds", status_code=201, operation_id="worlds_create")
async def create_world(
    body: WorldIn, c: ServerContainer = Depends(get_container), worlds: WorldService = Depends(world_service)
) -> World:
    async with write(c):
        return await worlds.create_world(name=body.name, description=body.description, rules=body.rules)


@router.get("/worlds/{world_id}", operation_id="worlds_get")
async def get_world(
    world_id: WorldId,
    c: ServerContainer = Depends(get_container),
    worlds: WorldService = Depends(world_service),
    entities: EntityService = Depends(entity_service),
) -> WorldWorkspaceOut:
    async with read(c):
        detail = await _detail(c, await worlds.get_world(world_id))
        return extended(WorldWorkspaceOut, detail, rule_schema=await entities.document_schema(world_id))


@router.patch("/worlds/{world_id}", operation_id="worlds_update")
async def update_world(
    world_id: WorldId,
    body: WorldPatch,
    c: ServerContainer = Depends(get_container),
    worlds: WorldService = Depends(world_service),
) -> World:
    async with write(c):
        return await worlds.update_world(
            world_id,
            name=body.name,
            description=body.description,
            rules=body.rules,
            license_note=body.license_note,
            file_tree=tuple(body.file_tree) if body.file_tree is not None else None,
        )


@router.delete("/worlds/{world_id}", status_code=204, operation_id="worlds_delete")
async def delete_world(
    world_id: WorldId, c: ServerContainer = Depends(get_container), worlds: WorldService = Depends(world_service)
) -> Response:
    async with write(c):
        await worlds.delete_world(world_id)
    return Response(status_code=204)


@router.post("/worlds/{world_id}/fork", status_code=201, operation_id="worlds_fork")
async def fork_world(
    world_id: WorldId,
    body: ForkIn,
    c: ServerContainer = Depends(get_container),
    worlds: WorldService = Depends(world_service),
) -> World:
    async with write(c):
        return await worlds.fork_world(world_id, name=body.name)


@router.get("/worlds/{world_id}/document-directory", operation_id="worlds_document_directory")
async def document_directory(
    world_id: WorldId, attributes_first: bool = False, c: ServerContainer = Depends(get_container)
) -> list[DocumentDirectoryEntry]:
    async with read(c) as u:
        return list(await u.entities.directory(world_id, attributes_first=attributes_first))


@router.get("/worlds/{world_id}/document-search", operation_id="worlds_document_search")
async def document_search(
    world_id: WorldId, q: str, c: ServerContainer = Depends(get_container)
) -> list[DocumentSearchHit]:
    async with read(c) as u:
        return list(await u.entities.search_text(world_id, q))


@router.get("/worlds/{world_id}/entities", operation_id="worlds_entities")
async def list_entities(
    world_id: WorldId,
    doc_type: str | None = None,
    q: str | None = None,
    c: ServerContainer = Depends(get_container),
    entities: EntityService = Depends(entity_service),
) -> list[EntityOut]:
    async with read(c):
        found = await entities.list_entities(world_id, doc_type=doc_type, q=q)
        return await entity_out_list(c.repos.media_assets, found)


@router.post("/worlds/{world_id}/entities", status_code=201, operation_id="worlds_entities_create")
async def create_entity(
    world_id: WorldId,
    body: EntityIn,
    c: ServerContainer = Depends(get_container),
    entities: EntityService = Depends(entity_service),
) -> EntityOut:
    async with write(c):
        entity = await entities.create_entity(
            world_id,
            name=body.name,
            avatar_ref=body.avatar_ref,
            doc_type=body.doc_type,
            aliases=body.aliases,
            summary=body.summary,
            attributes=body.attributes,
            meta=body.meta,
            parent_id=body.parent_id,
        )
        imgs = await body_images(c.repos.media_assets, entity.body_markdown)
    return EntityOut.of(entity, images=imgs)


@router.get("/worlds/{world_id}/knowledge-preview", operation_id="worlds_knowledge_preview")
async def knowledge_preview(
    world_id: WorldId,
    entity_id: EntityId | None = None,
    c: ServerContainer = Depends(get_container),
    entities: EntityService = Depends(entity_service),
) -> list[KnowledgePageOut]:
    async with read(c):
        person = await entities.get_entity(entity_id) if entity_id else None
    if person is not None and person.container_id != world_id:
        raise NotFound("entity", entity_id or "")
    if person is not None and person.doc_type != "character":
        raise ValidationError("Only characters have seat knowledge")
    own = own_knowledge(person) if person is not None else ""
    return [KnowledgePageOut(title="Personal knowledge", source="self", text=own)] if own else []


@router.get("/entities/{entity_id}", operation_id="entities_get")
async def get_entity(
    entity_id: EntityId, c: ServerContainer = Depends(get_container), entities: EntityService = Depends(entity_service)
) -> EntityOut:
    async with read(c):
        entity = await entities.get_entity(entity_id)
        imgs = await body_images(c.repos.media_assets, entity.body_markdown)
        return EntityOut.of(entity, images=imgs)


@router.patch("/entities/{entity_id}", operation_id="entities_update")
async def update_entity(
    entity_id: EntityId,
    body: EntityPatch,
    c: ServerContainer = Depends(get_container),
    entities: EntityService = Depends(entity_service),
) -> EntityOut:
    async with write(c):
        entity = await entities.update_entity(
            entity_id,
            name=body.name,
            doc_type=body.doc_type,
            aliases=body.aliases,
            summary=body.summary,
            attributes=body.attributes,
            avatar_ref=body.avatar_ref,
            clear_avatar=body.clear_avatar,
            meta=body.meta,
            clear_meta=body.clear_meta,
            expected_fingerprint=body.expected_fingerprint,
        )
        imgs = await body_images(c.repos.media_assets, entity.body_markdown)
    return EntityOut.of(entity, images=imgs)


@router.delete("/entities/{entity_id}", status_code=204, operation_id="entities_delete")
async def delete_entity(
    entity_id: EntityId, c: ServerContainer = Depends(get_container), entities: EntityService = Depends(entity_service)
) -> Response:
    async with write(c):
        await entities.delete_entity(entity_id)
    return Response(status_code=204)


body_router = APIRouter(tags=["worlds"])


async def _authenticate_document_socket(ws: WebSocket, c: ServerContainer) -> bool:
    host = ws.headers.get("host")
    if not host_allowed(host, c.config) or not origin_allowed(ws.headers.get("origin"), host, c.config):
        await ws.close(code=4403)
        return False
    await ws.accept()
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=c.config.server.realtime.auth_timeout_s)
        msg = RealtimeAuth.model_validate_json(raw)
        forwarded = ws.headers.get("x-forwarded-for")
        auth = await authenticate(
            c,
            authorization=f"Bearer {msg.token}" if msg.token else None,
            host=ws.client.host if ws.client else "",
            proxied=bool(forwarded or ws.headers.get("x-forwarded-host")),
            forwarded_for=forwarded,
        )
        if not auth.principal.is_owner:
            await ws.close(code=4403)
            return False
    except (DomainError, ValueError, TimeoutError):
        await ws.close(code=4401)
        return False
    finally:
        await close_current_session()
    return True


@body_router.websocket("/entities/{entity_id}/body")
async def document_socket(ws: WebSocket, entity_id: EntityId) -> None:
    from fireside.models.events import BodyChanged
    from fireside.world.service.bodies import WorldBodyService

    c: ServerContainer = ws.app.state.container
    if not await _authenticate_document_socket(ws, c):
        return
    bodies = await c.load(WorldBodyService)
    updates: asyncio.Queue[bytes] = asyncio.Queue()

    def incoming(event: BodyChanged) -> None:
        if event.entity_id == entity_id:
            updates.put_nowait(event.update)

    unsubscribe = c.bus.subscribe(BodyChanged, incoming)

    async def send_updates() -> None:
        while True:
            await ws.send_bytes(await updates.get())

    sender = None
    try:
        state = await bodies.state(entity_id)
        await close_current_session()
        await ws.send_bytes(state)
        sender = asyncio.create_task(send_updates())
        while True:
            update = await ws.receive_bytes()
            async with write(c):
                await bodies.apply(entity_id, update)
            await close_current_session()
    except WebSocketDisconnect:
        pass
    except DomainError:
        await ws.close(code=4400)
    finally:
        unsubscribe()
        if sender is not None:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        await close_current_session()
