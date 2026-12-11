"""Collaboration rooms: the hot path, store coalescing, projection timing, compaction, barriers and recovery."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import loro
import pytest
from fireside_docs.collaboration import apply_update, export_updates, open_body, project, replace_markdown
from fireside_ioc import ApplicationContainer
from fireside_kernel.errors import NotFound, ValidationError

from fireside_bootstrap import bindings
from fireside_models.collab import DocumentAck, DocumentChange
from fireside_models.events import BodyReset
from fireside_models.ids import EntityId, WorldId
from fireside_models.world import StoredBody
from fireside_editor.collab import DocumentOutOfSync, DocumentUnavailable
from fireside_editor.config import CollabConfig
from fireside_editor.service.collab import DocumentRooms
from fireside_editor.service.document_bodies import DocumentBodyService
from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.worlds import WorldService
from tests.support.collab import same_version
from tests.support.env import Env, make_env

#: Timers short enough for tests; each test lengthens what it must not see fire.
QUIET = {
    "coalesce_s": 0.02,
    "debounce_s": 60.0,
    "max_wait_s": 120.0,
    "sweep_s": 3600.0,
    "compact_updates": 10_000,
    "compact_bytes": 1 << 30,
    "compact_age_s": 86_400.0,
    "idle_grace_s": 3600.0,
}


@dataclass
class Member:
    """A client of one room: its Loro document and the changes the room delivered to it."""

    rooms: DocumentRooms
    entity_id: EntityId
    name: str
    doc: loro.LoroDoc | None = None
    changes: list[DocumentChange] = field(default_factory=list)

    def __call__(self, change: DocumentChange) -> None:
        self.changes.append(change)
        if change.kind == "update" and self.doc is not None:
            apply_update(self.doc, change.update)

    async def join(self, *, resume: bool = False) -> bytes:
        version = self.doc.oplog_vv.encode() if resume and self.doc is not None else None
        sync = await self.rooms.join(self.entity_id, self.name, self, version=version)
        if self.doc is None or not resume:
            self.doc = open_body(sync.update)
        elif sync.update:
            apply_update(self.doc, sync.update)
        return sync.update

    def edit(self, markdown: str) -> bytes:
        assert self.doc is not None
        before = self.doc.oplog_vv
        replace_markdown(self.doc, markdown)
        return export_updates(self.doc, before)

    async def push(self, markdown: str) -> DocumentAck:
        return await self.rooms.push(self.entity_id, self.edit(markdown), member=self.name)

    @property
    def markdown(self) -> str:
        assert self.doc is not None
        return project(self.doc)


@dataclass
class Rig:
    env: Env
    rooms: DocumentRooms
    world_id: WorldId
    doc_id: EntityId

    def member(self, name: str) -> Member:
        return Member(self.rooms, self.doc_id, name)

    async def stored(self) -> tuple[StoredBody, str]:
        """The stored body and projection, read in a session of the test's own."""
        async with self.env.read() as repos:
            body = await repos.document_bodies.load_body(self.doc_id)
            entity = await repos.entities.get(self.doc_id)
        assert body is not None and entity is not None
        return body, entity.body_markdown

    async def stored_markdown(self) -> str:
        body, _ = await self.stored()
        return project(open_body(body.snapshot, body.updates))

    def count(self, monkeypatch: pytest.MonkeyPatch, *names: str) -> Counter[str]:
        """Count the calls the rooms make to these repository methods."""
        calls: Counter[str] = Counter()
        repo = self.env.repos.document_bodies
        for name in names:
            original = getattr(repo, name)

            def wrapper(*args: Any, _name: str = name, _original: Any = original, **kwargs: Any) -> Awaitable[Any]:
                calls[_name] += 1
                return _original(*args, **kwargs)

            monkeypatch.setattr(repo, name, wrapper)
        return calls


async def build_rig(env: Env, *, body: str | None = "Old stones.", **config: Any) -> Rig:
    env.container.bind_instance(CollabConfig, CollabConfig(**{**QUIET, **config}))
    rooms = await env.load(DocumentRooms)
    rooms.attach(env.bus)
    worlds = await env.load(WorldService)
    entities = await env.load(EntityService)
    async with env.write():
        world = await worlds.create_world(name="North")
        doc = await entities.create_entity(world.id, name="Tower", body_markdown=body)
    return Rig(env=env, rooms=rooms, world_id=world.id, doc_id=doc.id)


@pytest.fixture
async def make_rig(tmp_path: Any) -> AsyncIterator[Callable[..., Awaitable[Rig]]]:
    built: list[Rig] = []

    async def make(**config: Any) -> Rig:
        rig = await build_rig(await make_env(tmp_path), **config)
        built.append(rig)
        return rig

    yield make
    for rig in built:
        await rig.rooms.close()


async def until(predicate: Callable[[], Awaitable[bool]], timeout: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not await predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.01)


async def business_replace(rig: Rig, markdown: str) -> None:
    """A server-side edit in a business transaction, as an AI merge or a rename makes one."""
    bodies = await rig.env.load(DocumentBodyService)
    async with rig.env.write():
        await bodies.replace(rig.doc_id, markdown)


# ---------------------------------------------------------------------- the hot path


async def test_push_reaches_other_members_at_once_and_is_acknowledged_after_its_commit(
    make_rig: Callable[..., Awaitable[Rig]], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = await make_rig()
    a, b = rig.member("a"), rig.member("b")
    await a.join()
    await b.join()
    repo = rig.env.repos.document_bodies
    insert = repo.insert_update
    inserted = asyncio.Event()
    release = asyncio.Event()

    async def slow_insert(*args: Any, **kwargs: Any) -> int | None:
        row = await insert(*args, **kwargs)
        inserted.set()
        await release.wait()  # The row is written but its transaction has not committed yet.
        return row

    monkeypatch.setattr(repo, "insert_update", slow_insert)
    push = asyncio.create_task(a.push("Old stones. New moss."))
    await asyncio.sleep(0)
    # The other member has the edit before anything is stored.
    assert b.markdown == "Old stones. New moss."
    assert [change.origin for change in b.changes] == ["a"] and a.changes == []
    await inserted.wait()
    await asyncio.sleep(0.05)
    assert not push.done(), "acknowledged before the commit"
    release.set()
    ack = await push
    body, markdown = await rig.stored()
    assert len(body.updates) == 1
    assert project(open_body(body.snapshot, body.updates)) == "Old stones. New moss."
    assert same_version(ack.version, a.doc.oplog_vv.encode())  # type: ignore[union-attr]
    # The projection is not part of the hot path.
    assert markdown == "Old stones."


async def test_pushes_neither_replay_history_nor_project_nor_compact(
    make_rig: Callable[..., Awaitable[Rig]], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = await make_rig()
    calls = rig.count(monkeypatch, "load_body", "insert_update", "project", "compact", "updates_after", "save_snapshot")
    a = rig.member("a")
    await a.join()
    for step in range(20):
        await a.push(f"Old stones. Step {step}.")
    assert calls == Counter(load_body=1, insert_update=20)
    body, markdown = await rig.stored()
    assert len(body.updates) == 20 and markdown == "Old stones."
    assert project(open_body(body.snapshot, body.updates)) == "Old stones. Step 19."


async def test_edits_within_the_coalescing_window_are_stored_as_one_row(
    make_rig: Callable[..., Awaitable[Rig]], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = await make_rig(coalesce_s=0.2)
    calls = rig.count(monkeypatch, "insert_update")
    a = rig.member("a")
    await a.join()
    acks = await asyncio.gather(*(a.push(f"Old stones. Word {n}.") for n in range(5)))
    assert calls["insert_update"] == 1
    assert all(same_version(ack.version, a.doc.oplog_vv.encode()) for ack in acks)  # type: ignore[union-attr]
    body, _ = await rig.stored()
    assert len(body.updates) == 1


async def test_an_update_built_on_unknown_operations_or_garbage_is_refused(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig()
    a, b = rig.member("a"), rig.member("b")
    await a.join()
    await b.join()
    a.edit("Old stones. First.")  # Never pushed.
    second = a.edit("Old stones. First. Second.")
    with pytest.raises(DocumentOutOfSync):
        await rig.rooms.push(rig.doc_id, second, member="a")
    with pytest.raises(ValidationError):
        await rig.rooms.push(rig.doc_id, b"not a loro update", member="a")
    with pytest.raises(DocumentOutOfSync):
        await rig.rooms.push(rig.doc_id, a.edit("Old stones."), member="stranger")
    assert b.changes == []


async def test_join_returns_what_the_version_lacks(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig()
    a, b = rig.member("a"), rig.member("b")
    await a.join()
    await b.join()
    b_version = b.doc.oplog_vv.encode()  # type: ignore[union-attr]
    await rig.rooms.leave(rig.doc_id, "b")
    await a.push("Old stones. Ivy.")
    await a.push("Old stones. Ivy and moss.")
    resumed = await rig.rooms.join(rig.doc_id, "b", b, version=b_version)
    full = await rig.rooms.join(rig.doc_id, "c", rig.member("c"))
    assert 0 < len(resumed.update) < len(full.update)
    apply_update(b.doc, resumed.update)  # type: ignore[arg-type]
    assert b.markdown == "Old stones. Ivy and moss."
    assert project(open_body(full.update)) == "Old stones. Ivy and moss."
    with pytest.raises(ValidationError):
        await rig.rooms.join(rig.doc_id, "d", rig.member("d"), version=b"\xff\xfe garbage")


async def test_a_document_without_a_stored_body_is_seeded_when_a_room_opens(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig(body=None)
    async with rig.env.write():
        # Documents stored before their first edit have no body of their own.
        await rig.env.sql("UPDATE documents SET body_loro = X'' WHERE id = ?", (rig.doc_id,))
    before, _ = await rig.stored()
    assert before.snapshot == b"" and before.updates == ()
    a = rig.member("a")
    await a.join()
    seeded, markdown = await rig.stored()
    assert seeded.snapshot and seeded.updates == ()
    assert project(open_body(seeded.snapshot)) == a.markdown == markdown == ""
    await a.push("First words.")
    assert await rig.stored_markdown() == "First words."


# ---------------------------------------------------------------------- projection timing


async def test_projection_is_debounced_and_bounded_by_max_wait(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig(debounce_s=0.5, max_wait_s=1.5)
    a = rig.member("a")
    await a.join()
    loop = asyncio.get_running_loop()
    first = loop.time()
    await a.push("Old stones. Edit 0.")
    room = rig.rooms._rooms[rig.doc_id]  # noqa: SLF001 - The timer arithmetic is the subject of this test.
    assert room.project_timer is not None
    assert room.project_timer.when() == pytest.approx(first + 0.5, abs=0.2)
    # Continuous typing keeps moving the deadline, but never past the first unprojected edit plus max_wait.
    for step in range(1, 4):
        await asyncio.sleep(0.3)
        await a.push(f"Old stones. Edit {step}.")
    assert room.project_timer is not None
    assert room.project_timer.when() == pytest.approx(first + 1.5, abs=0.2)
    assert (await rig.stored())[1] == "Old stones."
    await until(lambda: _projected(rig, "Old stones. Edit 3."), timeout=5)
    assert loop.time() - first >= 1.3


async def _projected(rig: Rig, markdown: str) -> bool:
    return (await rig.stored())[1] == markdown


async def test_last_member_leaving_projects_at_once_and_the_idle_room_compacts_and_closes(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig(idle_grace_s=0.3)
    a = rig.member("a")
    await a.join()
    await a.push("Old stones. Fern.")
    await a.push("Old stones. Fern and ivy.")
    await rig.rooms.leave(rig.doc_id, "a")
    await until(lambda: _projected(rig, "Old stones. Fern and ivy."), timeout=1)
    body, _ = await rig.stored()
    assert len(body.updates) == 2 and rig.doc_id in rig.rooms.open_documents()
    await until(lambda: _compacted(rig), timeout=5)
    assert rig.doc_id not in rig.rooms.open_documents()
    assert await rig.stored_markdown() == "Old stones. Fern and ivy."


async def _compacted(rig: Rig) -> bool:
    body, _ = await rig.stored()
    return body.updates == () and rig.doc_id not in rig.rooms.open_documents()


async def test_a_member_joining_during_the_grace_period_keeps_the_room(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig(idle_grace_s=0.2)
    a = rig.member("a")
    await a.join()
    await a.push("Old stones. Lichen.")
    await rig.rooms.leave(rig.doc_id, "a")
    b = rig.member("b")
    await b.join()
    await asyncio.sleep(0.4)
    assert rig.doc_id in rig.rooms.open_documents()
    assert b.markdown == "Old stones. Lichen."


# ---------------------------------------------------------------------- compaction


async def test_compaction_deletes_only_the_rows_its_snapshot_covers(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig()
    a = rig.member("a")
    await a.join()
    edits = [a.edit(f"Old stones. Row {n}.") for n in range(3)]
    async with rig.env.write() as repos:
        ids = [await repos.document_bodies.insert_update(rig.doc_id, edit) for edit in edits]
    assert ids == sorted(ids) and None not in ids
    covered = open_body((await rig.stored())[0].snapshot, edits[:2])
    async with rig.env.write() as repos:
        assert await repos.document_bodies.compact(
            rig.doc_id, covered.export(loro.ExportMode.Snapshot()), project(covered), through_id=ids[1]
        )
    body, markdown = await rig.stored()
    assert len(body.updates) == 1 and body.through_id == ids[2]
    assert markdown == "Old stones. Row 1."
    assert project(open_body(body.snapshot, body.updates)) == "Old stones. Row 2."


async def test_an_edit_arriving_during_compaction_is_stored_after_its_watermark(
    make_rig: Callable[..., Awaitable[Rig]], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = await make_rig(compact_updates=2)
    a, b = rig.member("a"), rig.member("b")
    await a.join()
    await b.join()
    await a.push("Old stones. One.")
    await a.push("Old stones. One. Two.")
    repo = rig.env.repos.document_bodies
    compact = repo.compact
    racing: list[asyncio.Task[DocumentAck]] = []

    async def compact_while_b_types(*args: Any, **kwargs: Any) -> bool:
        racing.append(asyncio.create_task(b.push("Old stones. One. Two. Three.")))
        await asyncio.sleep(0.05)  # b's edit reaches the room while the snapshot is being written.
        return await compact(*args, **kwargs)

    monkeypatch.setattr(repo, "compact", compact_while_b_types)
    await rig.rooms.flush(rig.doc_id)
    ack = await racing[0]
    body, _ = await rig.stored()
    assert len(body.updates) == 1, "the racing edit is stored as a row above the watermark"
    assert project(open_body(body.snapshot, body.updates)) == "Old stones. One. Two. Three."
    assert same_version(ack.version, b.doc.oplog_vv.encode())  # type: ignore[union-attr]


async def test_compaction_delivers_business_rows_whose_events_have_not_arrived(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig()
    a, b = rig.member("a"), rig.member("b")
    await a.join()
    await b.join()
    await a.push("Old stones. Moss.")
    # A business transaction committed a row; its event is still on its way.
    stored, _ = await rig.stored()
    writer = open_body(stored.snapshot, stored.updates)
    before = writer.oplog_vv
    replace_markdown(writer, "Old stones. Moss. A bell.")
    async with rig.env.write() as repos:
        await repos.document_bodies.append_update(
            rig.doc_id, export_updates(writer, before), "Old stones. Moss. A bell."
        )
    # Shutdown compacts the room, and the compaction reads that row.
    await rig.rooms.close()
    assert a.markdown == b.markdown == "Old stones. Moss. A bell."
    body, markdown = await rig.stored()
    assert body.updates == () and markdown == "Old stones. Moss. A bell."


async def test_sweep_settles_overdue_rooms_and_compacts_the_dormant_backlog(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig(debounce_s=0.05, compact_updates=3)
    a = rig.member("a")
    await a.join()
    await a.push("Old stones. Swept.")
    room = rig.rooms._rooms[rig.doc_id]  # noqa: SLF001 - Simulate a lost timer.
    assert room.project_timer is not None
    room.project_timer.cancel()
    room.project_timer = None
    await asyncio.sleep(0.1)
    assert (await rig.stored())[1] == "Old stones."
    await rig.rooms.sweep()
    assert (await rig.stored())[1] == "Old stones. Swept."

    # A document nobody has open, whose log grew through business writes.
    async with rig.env.write():
        other = await (await rig.env.load(EntityService)).create_entity(
            rig.world_id, name="Bell", body_markdown="Iron."
        )
    bodies = await rig.env.load(DocumentBodyService)
    for word in ("Rust.", "Rust. Rope.", "Rust. Rope. Wind."):
        async with rig.env.write():
            await bodies.replace(other.id, word)
    async with rig.env.read() as repos:
        assert len((await repos.document_bodies.load_body(other.id)).updates) == 3  # type: ignore[union-attr]
    await rig.rooms.sweep()
    async with rig.env.read() as repos:
        stored = await repos.document_bodies.load_body(other.id)
        assert stored is not None and stored.updates == ()
        assert project(open_body(stored.snapshot)) == "Rust. Rope. Wind."
        assert (await repos.entities.get(other.id)).body_markdown == "Rust. Rope. Wind."  # type: ignore[union-attr]
    assert other.id not in rig.rooms.open_documents()


async def test_the_periodic_sweep_runs_after_start(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig(sweep_s=0.05, compact_updates=2)
    for word in ("Old stones. Dew.", "Old stones. Dew. Frost."):
        await business_replace(rig, word)
    await rig.rooms.start()
    await until(lambda: _log_empty(rig), timeout=5)
    assert (await rig.stored())[1] == "Old stones. Dew. Frost."


async def _log_empty(rig: Rig) -> bool:
    return (await rig.stored())[0].updates == ()


# ---------------------------------------------------------------------- locks and barriers


async def test_background_work_skips_a_busy_room_and_barriers_wait_for_it(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig()
    a = rig.member("a")
    await a.join()
    room = rig.rooms._rooms[rig.doc_id]  # noqa: SLF001 - Hold the room's lock as a barrier would.
    await room.lock.acquire()
    push = asyncio.create_task(a.push("Old stones. Held."))
    await asyncio.sleep(0.2)
    # The store timer fired, found the room busy and came back later instead of queueing on the lock.
    assert not push.done()
    assert all(task.done() for task in rig.rooms._tasks)  # noqa: SLF001
    flush = asyncio.create_task(rig.rooms.flush(rig.doc_id))
    await asyncio.sleep(0.1)
    assert not flush.done(), "a barrier waits for the lock"
    room.lock.release()
    await flush
    assert push.done() and same_version((await push).version, a.doc.oplog_vv.encode())  # type: ignore[union-attr]
    assert (await rig.stored())[1] == "Old stones. Held."


async def test_barriers_refuse_to_run_inside_a_write_transaction(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig()
    async with rig.env.write():
        with pytest.raises(RuntimeError):
            await rig.rooms.flush(rig.doc_id)
        with pytest.raises(RuntimeError):
            await rig.rooms.flush_all()


async def test_flush_stores_and_projects_pending_edits_and_container_flush_is_scoped(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig(coalesce_s=5.0)
    a = rig.member("a")
    await a.join()
    push = asyncio.create_task(a.push("Old stones. Flushed."))
    await asyncio.sleep(0.05)
    assert not push.done()
    async with rig.env.write():
        other_world = await (await rig.env.load(WorldService)).create_world(name="South")
    await rig.rooms.flush_container(other_world.id)
    assert not push.done()
    await rig.rooms.flush_container(rig.world_id)
    assert push.done()
    assert (await rig.stored())[1] == "Old stones. Flushed."


async def test_close_stores_projects_and_compacts_every_room(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig(coalesce_s=5.0)
    a = rig.member("a")
    await a.join()
    await rig.rooms.flush(rig.doc_id)
    push = asyncio.create_task(a.push("Old stones. Shutdown."))
    await asyncio.sleep(0.05)
    await rig.rooms.close()
    assert same_version((await push).version, a.doc.oplog_vv.encode())  # type: ignore[union-attr]
    body, markdown = await rig.stored()
    assert body.updates == () and markdown == "Old stones. Shutdown."
    assert project(open_body(body.snapshot)) == "Old stones. Shutdown."
    with pytest.raises(DocumentUnavailable):
        await rig.rooms.join(rig.doc_id, "late", rig.member("late"))


# ---------------------------------------------------------------------- recovery


async def test_startup_recovery_compacts_and_projects_rows_left_by_a_crash(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig()
    a = rig.member("a")
    await a.join()
    await a.push("Old stones. Before the crash.")
    await a.push("Old stones. Before the crash, twice.")
    # The process dies: the acknowledged rows are stored, the projection and compaction never ran.
    for room in rig.rooms._rooms.values():  # noqa: SLF001
        room.cancel_timers()
    body, markdown = await rig.stored()
    assert len(body.updates) == 2 and markdown == "Old stones."

    restarted_container = ApplicationContainer()
    bindings.install(restarted_container, rig.env.repos)
    restarted_container.bind_instance(CollabConfig, CollabConfig(**QUIET))
    restarted = await restarted_container.load(DocumentRooms)
    assert restarted is not rig.rooms
    try:
        assert await restarted.recover() == 1
        body, markdown = await rig.stored()
        assert body.updates == () and markdown == "Old stones. Before the crash, twice."
        assert restarted.open_documents() == frozenset()
    finally:
        await restarted.close()


# ---------------------------------------------------------------------- business writes and destructive changes


async def test_business_writes_reach_members_and_the_projection_is_rewritten(
    make_rig: Callable[..., Awaitable[Rig]],
) -> None:
    rig = await make_rig()
    a = rig.member("a")
    await a.join()
    await a.push("Old stones. Typed.")
    await business_replace(rig, "Old stones. Typed. Merged.")
    assert a.markdown == "Old stones. Typed. Merged."
    assert [change.kind for change in a.changes] == ["update"] and a.changes[0].origin is None
    await a.push("Old stones. Typed. Merged. Typed again.")
    await rig.rooms.flush(rig.doc_id)
    assert (await rig.stored())[1] == "Old stones. Typed. Merged. Typed again."


async def test_deleting_the_document_or_its_world_ends_the_room(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig(coalesce_s=5.0)
    a = rig.member("a")
    await a.join()
    pending = asyncio.create_task(a.push("Old stones. Lost with the document."))
    await asyncio.sleep(0.05)
    async with rig.env.write():
        await (await rig.env.load(EntityService)).delete_entity(rig.doc_id)
    assert a.changes[-1].kind == "removed"
    with pytest.raises(NotFound):
        await pending
    assert rig.doc_id not in rig.rooms.open_documents()

    async with rig.env.write():
        other = await (await rig.env.load(EntityService)).create_entity(rig.world_id, name="Gate", body_markdown="Oak.")
    b = Member(rig.rooms, other.id, "b")
    await b.join()
    async with rig.env.write():
        await (await rig.env.load(WorldService)).delete_world(rig.world_id)
    assert b.changes[-1].kind == "removed"
    assert rig.rooms.open_documents() == frozenset()


async def test_a_reset_body_closes_the_room_and_fails_pending_pushes(make_rig: Callable[..., Awaitable[Rig]]) -> None:
    rig = await make_rig(coalesce_s=5.0)
    a = rig.member("a")
    await a.join()
    pending = asyncio.create_task(a.push("Old stones. Rewritten."))
    await asyncio.sleep(0.05)
    rig.env.bus.publish([BodyReset(entity_id=rig.doc_id)])
    assert a.changes[-1].kind == "reset"
    with pytest.raises(DocumentOutOfSync):
        await pending
    assert rig.doc_id not in rig.rooms.open_documents()


async def test_document_rooms_uses_bound_projection_hook_without_workshop_services(tmp_path: Any) -> None:
    """DocumentRooms calls the bound DocumentProjectionHook in the projection transaction without authoring services."""
    from fireside_docs.document import DocumentLinkTarget, LinkCatalog
    from fireside_editor.collab import DocumentProjectionHook
    from fireside_kernel.clock import FrozenClock
    from fireside_kernel.context import write_transaction
    from fireside_kernel.events import InProcessEventBus
    from fireside_kernel.repositories import TransactionScope
    from fireside_models.ids import new_entity_id, new_world_id
    from fireside_models.world import Entity, World
    from fireside_store.database import Database
    from fireside_store.orm.transaction import transaction_scope
    from fireside_store.repositories import Repositories

    clock = FrozenClock()
    bus = InProcessEventBus()
    db = Database(tmp_path / "editor.db")
    await db.migrate()
    db.bind(bus=bus, clock=clock)
    repos = Repositories(clock)

    world_id = new_world_id()
    entity_id = new_entity_id()
    target_id = new_entity_id()
    now = clock.now()
    async with transaction_scope():
        await repos.worlds.add(World(id=world_id, name="Harbor", created_at=now, updated_at=now))
        await repos.entities.add(
            Entity(
                id=entity_id,
                container_id=world_id,
                name="Lighthouse",
                doc_type="location",
                body_markdown="Old stones.",
                created_at=now,
                updated_at=now,
            )
        )

    catalog_calls: list[WorldId] = []
    follow_ups: list[tuple[WorldId, frozenset[str], bool]] = []

    class _StubHook:
        async def catalog_for(self, container_id: WorldId, /) -> LinkCatalog:
            catalog_calls.append(container_id)
            return LinkCatalog([DocumentLinkTarget(entity_id=target_id, name="Bell Tower", folder=("North",))])

        async def after_projection(self, container_id: WorldId, added_targets: frozenset[str]) -> None:
            follow_ups.append((container_id, added_targets, write_transaction.get()))

    container = ApplicationContainer()
    container.bind_instance(type(repos.document_bodies), repos.document_bodies)
    container.bind_instance(type(repos.entities), repos.entities)
    container.bind_instance(DocumentProjectionHook, _StubHook())
    container.bind_instance(TransactionScope, transaction_scope)
    container.bind_instance(CollabConfig, CollabConfig(**QUIET))
    rooms = await container.load(DocumentRooms)
    rooms.attach(bus)
    try:
        member = Member(rooms, entity_id, "editor")
        await member.join()
        await member.push("Old stones. See [[Bell Tower]] and [[Harbor Master]].")
        await rooms.flush(entity_id)
    finally:
        await rooms.close()
        await db.dispose()

    assert catalog_calls and set(catalog_calls) == {world_id}
    assert follow_ups == [(world_id, frozenset({"Bell Tower", "Harbor Master"}), True)]
