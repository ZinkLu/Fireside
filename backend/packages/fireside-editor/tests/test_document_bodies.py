"""Document body service: business edits append updates and announce them, and never compact inline."""

from __future__ import annotations

import pytest
from fireside_models.events import BodyChanged
from fireside_docs.collaboration import (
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

from fireside_store.repos.docs import DocumentBodyRepository
from fireside_editor.service.document_bodies import DocumentBodyService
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

    async def append_update(self, entity_id: EntityId, update: bytes, markdown: str) -> None:
        self.updates.setdefault(entity_id, []).append(update)
        self.markdown[entity_id] = markdown

    async def save_snapshot(self, entity_id: EntityId, snapshot: bytes, markdown: str) -> None:
        self.snapshots[entity_id] = snapshot
        self.updates[entity_id] = []
        self.markdown[entity_id] = markdown


class _Events:
    def __init__(self) -> None:
        self.collected: list[DomainEvent] = []

    def collect(self, event: DomainEvent) -> None:
        self.collected.append(event)


async def test_body_service_appends_updates_and_never_compacts_inline() -> None:
    eid = EntityId("ent_demo")
    seed = initial_body_state("See [[Old]]")
    repo = _MemoryBodies({eid: (seed, "See [[Old]]")})
    events = _Events()
    container = ApplicationContainer()
    container.bind_instance(DocumentBodyRepository, repo)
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

    client = open_body(repo.snapshots[eid], repo.updates[eid])
    vec = client.oplog_vv
    replace_markdown(client, "See [[Old]] and [[New]] with [[Tower]]")
    applied = await service.apply(eid, export_updates(client, vec))
    assert applied.markdown == "See [[Old]] and [[New]] with [[Tower]]"
    assert applied.added_targets == frozenset({"Tower"})
    assert repo.markdown[eid] == applied.markdown
    assert len(repo.updates[eid]) == 2

    # However long the log grows, a business edit appends one row and leaves the snapshot alone: compaction belongs
    # to the collaboration rooms, which run it in the background under the document's lock.
    for i in range(80):
        vec = client.oplog_vv
        replace_markdown(client, f"See [[Old]] step {i}")
        await service.apply(eid, export_updates(client, vec))
    assert len(repo.updates[eid]) == 82
    assert repo.snapshots[eid] == seed
    assert project(open_body(repo.snapshots[eid], repo.updates[eid])) == "See [[Old]] step 79"
    assert repo.markdown[eid] == "See [[Old]] step 79"
    assert sum(isinstance(event, BodyChanged) for event in events.collected) == 82

    with pytest.raises(NotFound):
        await service.read(EntityId("ent_missing"))
