"""An isolated database and playable adventure for integration tests."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fireside_ioc import ApplicationContainer, BaseService
from fireside_kernel.clock import FrozenClock
from fireside_kernel.events import DomainEvent, InProcessEventBus
from fireside_models.ids import EntityId, ModuleId, ModuleVersionId, WorldId
from sqlalchemy.exc import SQLAlchemyError

from fireside.bootstrap import bindings
from fireside.store.database import Database
from fireside.store.orm.errors import translate_db_error
from fireside.store.orm.session import close_current_session, get_current_session
from fireside.store.orm.transaction import transaction_scope
from fireside.store.repositories import SqlRepositories
from fireside_models.module import ModuleCast


@dataclass
class Env:
    db: Database
    repos: SqlRepositories
    clock: FrozenClock
    bus: InProcessEventBus
    container: ApplicationContainer
    events: list[DomainEvent] = field(default_factory=list)

    async def load[S: BaseService](self, cls: type[S]) -> S:
        """Load an application service from the test container."""
        return await self.container.load(cls)

    @asynccontextmanager
    async def write(self) -> AsyncGenerator[SqlRepositories]:
        """Open a test write transaction."""
        async with transaction_scope():
            yield self.repos

    async def sql(self, statement: str, params: tuple[object, ...] = ()) -> None:
        """Run raw SQL to exercise database constraints."""
        session = get_current_session()
        try:
            conn = await session.connection()
            await conn.exec_driver_sql(statement, params)
        except SQLAlchemyError as exc:
            raise translate_db_error(exc) from exc

    @asynccontextmanager
    async def read(self) -> AsyncGenerator[SqlRepositories]:
        """Close the read session after the test operation."""
        try:
            yield self.repos
        finally:
            await close_current_session()


async def make_env(tmp_path: Path, *, name: str = "fireside.db") -> Env:
    db = Database(tmp_path / name)
    await db.migrate()
    clock = FrozenClock()
    bus = InProcessEventBus()
    db.bind(bus=bus, clock=clock)
    repos = SqlRepositories(clock)
    container = ApplicationContainer()
    bindings.install(container, repos)
    env = Env(db=db, repos=repos, clock=clock, bus=bus, container=container)
    bus.subscribe(DomainEvent, env.events.append)
    return env


@dataclass(frozen=True, kw_only=True)
class Seeded:
    module_id: ModuleId
    world_id: WorldId
    version_id: ModuleVersionId
    entity_ids: dict[str, EntityId]  # Map names to entity IDs.


WORLD_FACT = "Fog rolls over the Gray Harbor wharf at midnight."
SECRET = "Oren signed the letter."  # noqa: S105
SELF_NOTE = "You hid a brass key at the tavern."


async def seed(env: Env) -> Seeded:
    from fireside.module.service.modules import ModuleService
    from fireside.world.service.entities import EntityService

    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    async with transaction_scope():
        workspace = await modules.create(title="The Midnight Letter")
        world_id = workspace.world.id
        ids: dict[str, EntityId] = {}
        for name, description, body, hp in (
            ("Mara", "A harbor watch officer", SELF_NOTE, 10),
            ("Quinn", "A merchant", "You grew up at the harbor.", 8),
            ("Oren", "A scribe", SECRET, 6),
        ):
            entity = await entities.create_entity(
                world_id,
                name=name,
                doc_type="character",
                summary=description,
                body_markdown=body,
                attributes={"hp": hp},
            )
            ids[name] = entity.id
        tavern = await entities.create_entity(
            world_id, name="Tavern", doc_type="text", body_markdown=f"{WORLD_FACT} The cellar holds an old ledger."
        )
        ids[tavern.name] = tavern.id
        await modules.update(
            workspace.module.id,
            expected_revision=workspace.module.revision,
            cast=(
                ModuleCast(entity_id=ids["Mara"]),
                ModuleCast(entity_id=ids["Quinn"]),
                ModuleCast(entity_id=ids["Oren"], role="npc"),
            ),
        )
        version = await modules.save_version(workspace.module.id)
    return Seeded(module_id=workspace.module.id, world_id=world_id, version_id=version.id, entity_ids=ids)


__all__ = ["Env", "SECRET", "SELF_NOTE", "Seeded", "WORLD_FACT", "make_env", "seed"]
