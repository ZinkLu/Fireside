"""Document body service: incremental updates, compaction and change events."""

from __future__ import annotations

import pytest
from fireside_models.events import BodyChanged
from fireside_docs.collaboration import (
    export_snapshot,
    export_updates,
    initial_body_state,
    open_body,
    project,
    replace_markdown,
)
from fireside_ioc import ApplicationContainer
from fireside_kernel.errors import NotFound
from fireside_kernel.events import DomainEvent, EventCollector
from fireside_models.ids import EntityId

from fireside.store.repos.docs import SqlDocumentBodyRepository
from fireside.world.service.document_bodies import COMPACT_THRESHOLD, DocumentBodyService
from fireside_models.world import StoredBody


class _MemoryBodies:
    def __init__(self, initial: dict[EntityId, tuple[bytes, str]]) -> None:
        self.snapshots: dict[EntityId, bytes] = {k: v[0] for k, v in initial.items()}
        self.updates: dict[EntityId, list[bytes]] = {k: [] for k in initial}
        self.markdown: dict[EntityId, str] = {k: v[1] for k, v in initial.items()}

    async def load_body(self, entity_id: EntityId) -> StoredBody | None:
        if entity_id not in self.snapshots:
            return None
        return StoredBody(snapshot=self.snapshots[entity_id], updates=tuple(self.updates[entity_id]))

    async def append_update(self, entity_id: EntityId, update: bytes, markdown: str) -> int:
        self.updates.setdefault(entity_id, []).append(update)
        self.markdown[entity_id] = markdown
        return len(self.updates[entity_id])

    async def save_snapshot(self, entity_id: EntityId, snapshot: bytes, markdown: str) -> None:
        self.snapshots[entity_id] = snapshot
        self.updates[entity_id] = []
        self.markdown[entity_id] = markdown


class _Events:
    def __init__(self) -> None:
        self.collected: list[DomainEvent] = []

    def collect(self, event: DomainEvent) -> None:
        self.collected.append(event)


async def test_body_service_incremental_updates_and_compaction() -> None:
    eid = EntityId("ent_demo")
    repo = _MemoryBodies({eid: (initial_body_state("See [[Old]]"), "See [[Old]]")})
    events = _Events()
    container = ApplicationContainer()
    container.bind_instance(SqlDocumentBodyRepository, repo)
    container.bind_instance(EventCollector, events)
    service = await container.load(DocumentBodyService)

    unchanged = await service.replace(eid, "See [[Old]]")
    assert unchanged.added_targets == frozenset()
    assert events.collected == []

    replaced = await service.replace(eid, "See [[Old]] and [[New]]")
    assert replaced.previous == "See [[Old]]"
    assert replaced.markdown == "See [[Old]] and [[New]]"
    assert replaced.added_targets == frozenset({"New"})
    assert len(events.collected) == 1 and isinstance(events.collected[0], BodyChanged)
    assert len(repo.updates[eid]) == 1

    client = open_body(await service.state(eid))
    vec = client.oplog_vv
    replace_markdown(client, "See [[Old]] and [[New]] with [[Tower]]")
    applied = await service.apply(eid, export_updates(client, vec))
    assert applied.markdown == "See [[Old]] and [[New]] with [[Tower]]"
    assert applied.added_targets == frozenset({"Tower"})
    assert repo.markdown[eid] == applied.markdown
    assert len(repo.updates[eid]) == 2

    # Compaction triggers once pending delta count reaches COMPACT_THRESHOLD.
    for i in range(COMPACT_THRESHOLD - 2):
        vec = client.oplog_vv
        replace_markdown(client, f"See [[Old]] step {i}")
        await service.apply(eid, export_updates(client, vec))
    assert repo.updates[eid] == []
    assert project(open_body(repo.snapshots[eid])) == f"See [[Old]] step {COMPACT_THRESHOLD - 3}"

    # Verify fresh snapshot reads cleanly.
    assert project(open_body(export_snapshot(open_body(await service.state(eid))))) == repo.markdown[eid]

    with pytest.raises(NotFound):
        await service.state(EntityId("ent_missing"))
