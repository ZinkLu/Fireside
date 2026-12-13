"""In-process document collaboration rooms.

A room holds one document's body hydrated in memory. Pushed edits are imported into it and delivered to the other
members at once; storing, projecting and compacting happen afterwards, off the request path:

- Edits arriving within `coalesce_s` are stored as one update row. A push is acknowledged only after that row
  commits.
- The Markdown projection, link resolution and rule refresh run `debounce_s` after the last edit, and at the latest
  `max_wait_s` after the first unprojected one.
- The update log is compacted from the hydrated body when it reaches `compact_updates` rows or `compact_bytes`
  bytes, when its oldest row is `compact_age_s` old, and `idle_grace_s` after the last member left. Compaction
  stores a snapshot covering the rows up to a watermark and deletes exactly those rows in the same transaction.
- A periodic sweep catches overdue work, compacts the stored backlog of documents without a room and evicts idle
  rooms. Startup reconciles documents that an unclean shutdown left with uncompacted rows.

Each room has one lock. Background work (timers, sweeps, compaction) only tries it and skips a busy room, so it never
queues behind interactive work; barriers (`flush`, departures, shutdown) wait for it. Pushes never take it.

Writes made by business services inside their own transactions (AI merges, renames, imports) reach open rooms after
they commit, through `BodyChanged`; `BodyReset`, `DocumentRemoved` and `ContainerRemoved` close rooms whose stored
body was replaced or deleted.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from fireside_docs.live import LiveBody
from fireside_docs.table_ui import validate_xml
from fireside_docs.wiki_grammar import targets
from fireside_ioc import BaseService
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError, NotFound, ValidationError
from fireside_kernel.events import EventBus, Unsubscribe
from fireside_kernel.repositories import TransactionScope

from fireside_editor.collab import DocumentListener, DocumentOutOfSync, DocumentProjectionHook, DocumentUnavailable
from fireside_editor.config import CollabConfig
from fireside_models.collab import DocumentAck, DocumentChange, DocumentSync
from fireside_models.events import BodyChanged, BodyReset, ContainerRemoved, DocumentRemoved
from fireside_models.ids import EntityId, WorldId
from fireside_models.world import TableUiMeta
from fireside_store.repos.docs import DocumentBodyRepository
from fireside_store.repos.world import EntityRepository

logger = logging.getLogger(__name__)

#: How soon a timer retries a room whose lock a barrier holds.
_RETRY_S = 0.05


class _Gone(Exception):
    """The document disappeared while a room was storing it."""


def _settled(task: asyncio.Task[Any]) -> None:
    """Retrieve the outcome of storage work whose caller stopped waiting; a failure is logged, not lost."""
    if not task.cancelled() and task.exception() is not None:
        logger.error("document storage work failed after its caller left", exc_info=task.exception())


@dataclass(eq=False)
class _Room:
    entity_id: EntityId
    ready: asyncio.Future[None]
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    container_id: WorldId = WorldId("")
    body: LiveBody | None = None
    #: Every update row up to this id is part of the body.
    through_id: int = 0
    #: The last stored Markdown projection.
    markdown: str = ""
    #: A module reference that has no body of its own yet: its first change of text turns it into a rewrite. Until
    #: then edits that leave the text as it was are acknowledged without being stored.
    pristine: bool = False
    layout: bool = False
    members: dict[str, DocumentListener] = field(default_factory=dict)
    #: Pushes waiting for the commit of the next store.
    waiters: list[asyncio.Future[DocumentAck]] = field(default_factory=list)
    #: Committed updates delivered while the room was loading.
    early: list[bytes] = field(default_factory=list)
    #: Update rows and their bytes since the last compaction, and when the oldest of them appeared.
    backlog_rows: int = 0
    backlog_bytes: int = 0
    backlog_since: float | None = None
    #: When the projection fell behind the body, and when the latest edit arrived.
    stale_since: float | None = None
    #: A business write replaced the stored projection: write the next one even if it matches `markdown`.
    rewrite_projection: bool = False
    touched_at: float = 0.0
    left_at: float | None = None
    closed: bool = False
    store_timer: asyncio.TimerHandle | None = None
    project_timer: asyncio.TimerHandle | None = None
    idle_timer: asyncio.TimerHandle | None = None

    def loaded(self) -> LiveBody:
        if self.body is None:
            raise RuntimeError("document room used before it loaded")
        return self.body

    def cancel_timers(self) -> None:
        for timer in (self.store_timer, self.project_timer, self.idle_timer):
            if timer is not None:
                timer.cancel()
        self.store_timer = self.project_timer = self.idle_timer = None


class DocumentRooms(BaseService):
    """The in-process `DocumentCollab` implementation."""

    document_bodies: DocumentBodyRepository
    entities: EntityRepository
    projection: DocumentProjectionHook
    transaction: TransactionScope
    config: CollabConfig

    _rooms: dict[EntityId, _Room] = field(default_factory=dict, init=False)
    _tasks: set[asyncio.Task[Any]] = field(default_factory=set, init=False)
    #: Storage transactions in flight, awaited by `close` so that none outlives the database.
    _jobs: set[asyncio.Task[Any]] = field(default_factory=set, init=False)
    _sweeper: asyncio.Task[None] | None = field(default=None, init=False)
    _unsubscribe: list[Unsubscribe] = field(default_factory=list, init=False)
    _closed: bool = field(default=False, init=False)

    # ------------------------------------------------------------------ lifecycle
    def attach(self, bus: EventBus) -> None:
        """Hear committed business writes and destructive changes."""
        if self._unsubscribe:
            return
        self._unsubscribe = [
            bus.subscribe(BodyChanged, self._on_body_changed),
            bus.subscribe(BodyReset, self._on_body_reset),
            bus.subscribe(DocumentRemoved, self._on_document_removed),
            bus.subscribe(ContainerRemoved, self._on_container_removed),
        ]

    async def start(self) -> None:
        """Reconcile what an unclean shutdown left behind, then start the periodic sweep."""
        self._closed = False
        await self.recover()
        if self._sweeper is None:
            self._sweeper = asyncio.get_running_loop().create_task(self._sweep_forever(), name="fireside-collab-sweep")

    async def recover(self) -> int:
        """Project and compact every document that still has update rows; return how many there were."""
        residual = await self._db(self.document_bodies.residual_entities)
        for entity_id in residual:
            try:
                await self._settle_dormant(entity_id)
            except DomainError as exc:
                logger.warning("document recovery skipped entity=%s: %s", entity_id, exc.message)
            except Exception:  # noqa: BLE001 - One damaged document must not keep the server from starting.
                logger.exception("document recovery failed entity=%s", entity_id)
        if residual:
            logger.info("document recovery reconciled %d document(s)", len(residual))
        return len(residual)

    async def close(self) -> None:
        """Shutdown barrier: store, project and compact every room, then stop."""
        self._closed = True
        if self._sweeper is not None:
            self._sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._sweeper
            self._sweeper = None
        for room in list(self._rooms.values()):
            room.cancel_timers()
        for room in list(self._rooms.values()):
            if not room.ready.done() or room.body is None:
                continue
            try:
                async with room.lock:
                    await self._settle(room, compact=True)
            except Exception:  # noqa: BLE001 - Shutdown continues with the other rooms.
                logger.exception("document room failed to settle at shutdown entity=%s", room.entity_id)
            self._evict(room, None)
        while self._tasks or self._jobs:
            await asyncio.gather(*list(self._tasks), *list(self._jobs), return_exceptions=True)
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []

    # ------------------------------------------------------------------ the DocumentCollab seam
    async def join(
        self, entity_id: EntityId, member: str, listener: DocumentListener, *, version: bytes | None = None
    ) -> DocumentSync:
        self._accepting()
        room = await self._room(entity_id)
        body = room.loaded()
        missing = body.missing_for(version)
        room.members[member] = listener
        room.left_at = None
        if room.idle_timer is not None:
            room.idle_timer.cancel()
            room.idle_timer = None
        logger.debug("document joined entity=%s member=%s members=%d", entity_id, member, len(room.members))
        # The stored version, not the room's: a member resends what is not durable yet and learns of its storage
        # only from an acknowledgement.
        return DocumentSync(update=missing, version=body.stored_version)

    async def leave(self, entity_id: EntityId, member: str) -> None:
        room = self._rooms.get(entity_id)
        if room is None or room.members.pop(member, None) is None:
            return
        logger.debug("document left entity=%s member=%s members=%d", entity_id, member, len(room.members))
        if not room.members and not room.closed:
            room.left_at = self._now()
            self._spawn(self._after_last_member(room), name="fireside-collab-leave")

    async def push(self, entity_id: EntityId, update: bytes, *, member: str) -> DocumentAck:
        room = self._rooms.get(entity_id)
        if room is None or room.closed or member not in room.members or room.body is None:
            # The room closed under the member (reset, shutdown) or it never joined: it must subscribe again.
            raise DocumentOutOfSync
        if room.layout:
            # Never broadcast or persist a partially valid XML edit. Import into a disposable
            # copy first, keeping the acknowledged body intact if validation fails.
            document = await self._db(lambda: self.entities.get(entity_id))
            if room.closed or document is None or not isinstance(document.meta, TableUiMeta):
                raise DocumentOutOfSync
            candidate = LiveBody.hydrate(room.loaded().snapshot()[0])
            if candidate.receive(update).pending:
                raise DocumentOutOfSync
            validate_xml(candidate.markdown(), document.meta.assets)
        received = room.body.receive(update)
        if received.pending:
            logger.warning("document update out of sync entity=%s member=%s", entity_id, member)
            raise DocumentOutOfSync
        if received.applied:
            self._deliver(room, DocumentChange(entity_id=entity_id, kind="update", update=update, origin=member))
            self._touch(room)
        ack: asyncio.Future[DocumentAck] = asyncio.get_running_loop().create_future()
        room.waiters.append(ack)
        self._schedule_store(room)
        return await ack

    async def flush(self, entity_id: EntityId) -> None:
        self._outside_transaction()
        room = self._rooms.get(entity_id)
        if room is not None:
            await self._flush_room(room)

    async def flush_container(self, container_id: WorldId) -> None:
        self._outside_transaction()
        for room in list(self._rooms.values()):
            if room.container_id == container_id or not room.ready.done():
                await self._flush_room(room)

    async def flush_all(self) -> None:
        self._outside_transaction()
        for room in list(self._rooms.values()):
            await self._flush_room(room)

    # ------------------------------------------------------------------ introspection
    def open_documents(self) -> frozenset[EntityId]:
        return frozenset(self._rooms)

    # ------------------------------------------------------------------ rooms
    async def _room(self, entity_id: EntityId) -> _Room:
        room = self._rooms.get(entity_id)
        if room is not None:
            await asyncio.shield(room.ready)
            if room.closed:
                return await self._room(entity_id)
            return room
        room = _Room(entity_id=entity_id, ready=asyncio.get_running_loop().create_future())
        self._rooms[entity_id] = room
        try:
            await self._db(lambda: self._hydrate(room))
        except BaseException as exc:
            if self._rooms.get(entity_id) is room:
                del self._rooms[entity_id]
            room.closed = True
            if isinstance(exc, Exception):
                room.ready.set_exception(exc)
                room.ready.exception()  # Mark retrieved: the joiner that started loading reports it.
            else:
                room.ready.cancel()
            raise
        room.ready.set_result(None)
        room.touched_at = self._now()
        return room

    async def _hydrate(self, room: _Room) -> None:
        entity = await self.entities.get(room.entity_id)
        stored = await self.document_bodies.load_body(room.entity_id)
        if entity is None or stored is None:
            raise NotFound("document", room.entity_id)
        room.container_id = entity.container_id
        room.markdown = entity.body_markdown
        room.layout = entity.doc_type == "table_ui"
        room.pristine = bool(entity.source and not entity.source.overridden)
        if not stored.snapshot and not stored.updates:
            # A document that never stored a body gets its deterministic seed stored now, in this transaction, so the
            # room and every later business write build on the same stored state.
            body = LiveBody.seed(entity.body_markdown)
            snapshot, _ = body.snapshot()
            await self.document_bodies.save_snapshot(room.entity_id, snapshot, entity.body_markdown)
        else:
            body = LiveBody.hydrate(stored.snapshot, stored.updates)
        room.through_id = stored.through_id
        room.backlog_rows = len(stored.updates)
        room.backlog_bytes = sum(len(update) for update in stored.updates)
        room.backlog_since = self._now() if stored.updates else None
        for update in room.early:
            body.receive_stored(update)
        room.early.clear()
        room.body = body

    def _evict(self, room: _Room, change: DocumentChange | None, error: Exception | None = None) -> None:
        """Close a room, tell its members why, and fail the pushes still waiting for a commit."""
        room.closed = True
        room.cancel_timers()
        if self._rooms.get(room.entity_id) is room:
            del self._rooms[room.entity_id]
        members = room.members
        room.members = {}
        if change is not None:
            for listener in members.values():
                self._call(listener, change)
        waiters = room.waiters
        room.waiters = []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_exception(error or NotFound("document", room.entity_id))
                waiter.exception()  # The push may already have been abandoned by a closed connection.

    def _deliver(self, room: _Room, change: DocumentChange) -> None:
        for name, listener in list(room.members.items()):
            if name != change.origin:
                self._call(listener, change)

    @staticmethod
    def _call(listener: DocumentListener, change: DocumentChange) -> None:
        try:
            listener(change)
        except Exception:  # noqa: BLE001 - One member's delivery failure must not affect the others.
            logger.exception("document change delivery failed entity=%s", change.entity_id)

    # ------------------------------------------------------------------ timers
    def _touch(self, room: _Room) -> None:
        """The body changed: (re)arm the debounced projection, bounded by the max-wait ceiling."""
        now = self._now()
        room.touched_at = now
        if room.stale_since is None:
            room.stale_since = now
        due = min(now + self.config.debounce_s, room.stale_since + self.config.max_wait_s)
        self._arm_projection(room, due - now)

    def _arm_projection(self, room: _Room, delay: float) -> None:
        if room.project_timer is not None:
            room.project_timer.cancel()
        room.project_timer = asyncio.get_running_loop().call_later(max(0.0, delay), self._projection_due, room)

    def _projection_due(self, room: _Room) -> None:
        room.project_timer = None
        self._spawn(self._background(room, self._project_job), name="fireside-collab-project")

    async def _project_job(self, room: _Room) -> None:
        await self._store(room)
        await self._project(room)

    def _schedule_store(self, room: _Room) -> None:
        if room.store_timer is None:
            room.store_timer = asyncio.get_running_loop().call_later(self.config.coalesce_s, self._store_due, room)

    def _store_due(self, room: _Room) -> None:
        room.store_timer = None
        self._spawn(self._background(room, self._store_job), name="fireside-collab-store")

    async def _store_job(self, room: _Room) -> None:
        await self._store(room)
        if self._compaction_due(room):
            await self._compact(room)

    async def _background(self, room: _Room, job: Callable[[_Room], Awaitable[None]]) -> None:
        """Run best-effort work under the room's lock, or come back shortly if a barrier holds it."""
        if room.closed:
            return
        if room.lock.locked():
            self._retry_later(room, job)
            return
        async with room.lock:
            if room.closed:
                return
            try:
                await job(room)
            except _Gone:
                self._gone(room)
            except Exception:  # noqa: BLE001 - The next timer, sweep or barrier retries; pushes fail with it.
                logger.exception("document room work failed entity=%s", room.entity_id)

    def _retry_later(self, room: _Room, job: Callable[[_Room], Awaitable[None]]) -> None:
        if job == self._store_job:
            if room.store_timer is None:
                room.store_timer = asyncio.get_running_loop().call_later(_RETRY_S, self._store_due, room)
        elif job == self._project_job:
            if room.project_timer is None:
                self._arm_projection(room, _RETRY_S)
        elif room.idle_timer is None:
            room.idle_timer = asyncio.get_running_loop().call_later(_RETRY_S, self._idle_due, room)

    async def _after_last_member(self, room: _Room) -> None:
        """The last member left: store and project now, then compact and evict once the grace period passes."""
        try:
            await self._flush_room(room)
        except DomainError as exc:
            logger.warning("document flush after the last member failed entity=%s: %s", room.entity_id, exc.message)
        except Exception:  # noqa: BLE001 - The sweep retries.
            logger.exception("document flush after the last member failed entity=%s", room.entity_id)
        if room.closed or room.members:
            return
        if room.idle_timer is not None:
            room.idle_timer.cancel()
        room.idle_timer = asyncio.get_running_loop().call_later(self.config.idle_grace_s, self._idle_due, room)

    def _idle_due(self, room: _Room) -> None:
        room.idle_timer = None
        self._spawn(self._background(room, self._retire), name="fireside-collab-idle")

    async def _retire(self, room: _Room) -> None:
        if room.members or room.closed:
            return
        await self._settle(room, compact=True)
        # After settling, a pristine reference can only hold edits that left its text as it was: dropping them loses
        # nothing, and a client that still has them sends them again when it next joins.
        stored = room.pristine or not room.loaded().unstored
        if not room.members and not room.waiters and stored and room.stale_since is None:
            logger.debug("document room evicted entity=%s", room.entity_id)
            self._evict(room, None)

    # ------------------------------------------------------------------ barriers
    def _outside_transaction(self) -> None:
        if write_transaction.get():
            raise RuntimeError("Flush document rooms before opening a write transaction, not inside one")

    def _accepting(self) -> None:
        if self._closed:
            raise DocumentUnavailable("The server is shutting down")

    async def _flush_room(self, room: _Room) -> None:
        await asyncio.shield(room.ready)
        if room.closed:
            return
        async with room.lock:
            if room.closed:
                return
            try:
                await self._settle(room, compact=self._compaction_due(room))
            except _Gone:
                self._gone(room)

    async def _settle(self, room: _Room, *, compact: bool) -> None:
        """Store pending edits, refresh a stale projection, and compact if asked. Requires the room lock."""
        await self._store(room)
        await self._project(room)
        if compact:
            await self._compact(room)

    # ------------------------------------------------------------------ store, project, compact (room lock held)
    async def _store(self, room: _Room) -> None:
        """Commit the edits that are not stored yet as one update row, then acknowledge the pushes waiting on it."""
        body = room.loaded()
        if room.store_timer is not None:
            room.store_timer.cancel()
            room.store_timer = None
        cut = body.cut()
        waiters = room.waiters
        room.waiters = []
        if cut is None:
            self._acknowledge(waiters, body.version)
            return
        update, version = cut
        try:
            row, pristine_markdown = await self._db(lambda: self._write_update(room, update))
        except _Gone:
            self._fail(waiters, NotFound("document", room.entity_id))
            raise
        except BaseException as exc:
            self._fail(waiters, exc)
            raise
        if row is not None:
            body.mark_stored(version)
            if pristine_markdown is not None:
                room.pristine = False
                room.markdown = pristine_markdown
            room.backlog_rows += 1
            room.backlog_bytes += len(update)
            if room.backlog_since is None:
                room.backlog_since = self._now()
        # A pristine reference whose text did not change stores nothing: its text is still the world original's. Its
        # operations stay unstored, so that the first real change stores them together with everything they precede.
        self._acknowledge(waiters, version)

    async def _write_update(self, room: _Room, update: bytes) -> tuple[int | None, str | None]:
        # A pristine reference's text decides whether this edit turns it into a module rewrite.
        markdown = await self._projection_text(room) if room.pristine else None
        try:
            return await self.document_bodies.insert_update(room.entity_id, update, markdown=markdown), markdown
        except NotFound as exc:
            raise _Gone from exc

    async def _project(self, room: _Room) -> None:
        """Store the Markdown projection if the body moved since the last one, with its link and rule follow-ups."""
        if room.stale_since is None:
            return
        if room.project_timer is not None:
            room.project_timer.cancel()
            room.project_timer = None
        room.stale_since = None
        previous, rewrite = room.markdown, room.rewrite_projection
        room.rewrite_projection = False
        try:
            markdown = await self._db(lambda: self._write_projection(room, previous, rewrite=rewrite))
        except BaseException:
            room.rewrite_projection = room.rewrite_projection or rewrite
            raise
        room.markdown = markdown

    async def _write_projection(self, room: _Room, previous: str, *, rewrite: bool) -> str:
        markdown = await self._projection_text(room)
        if markdown == previous and not rewrite:
            return markdown
        if not await self.document_bodies.project(room.entity_id, markdown):
            raise _Gone
        await self._follow_up(room, previous, markdown)
        return markdown

    async def _follow_up(self, room: _Room, previous: str, markdown: str) -> None:
        added = frozenset(targets(markdown)) - frozenset(targets(previous))
        await self.projection.after_projection(room.container_id, added)

    async def _projection_text(self, room: _Room) -> str:
        return room.loaded().markdown(await self.projection.catalog_for(room.container_id))

    def _compaction_due(self, room: _Room) -> bool:
        if room.backlog_rows == 0:
            return False
        if room.backlog_rows >= self.config.compact_updates or room.backlog_bytes >= self.config.compact_bytes:
            return True
        return room.backlog_since is not None and self._now() - room.backlog_since >= self.config.compact_age_s

    async def _compact(self, room: _Room) -> None:
        """Replace the update log up to a watermark with a snapshot of the hydrated body, in one transaction."""
        if room.backlog_rows == 0:
            return
        previous = room.markdown
        through, markdown, fresh = await self._db(lambda: self._write_compaction(room, previous))
        room.through_id = through
        room.markdown = markdown
        room.pristine = False
        room.backlog_rows = room.backlog_bytes = 0
        room.backlog_since = None
        # Rows committed by business writes whose events have not arrived yet: the members get them now, and the
        # late events find nothing new.
        for update in fresh:
            self._deliver(room, DocumentChange(entity_id=room.entity_id, kind="update", update=update))
        logger.debug("document compacted entity=%s through=%d", room.entity_id, through)

    async def _write_compaction(self, room: _Room, previous: str) -> tuple[int, str, list[bytes]]:
        body = room.loaded()
        # Inside this write transaction nobody else can add rows: every row up to the watermark is read here and
        # imported (a no-op for the ones the body already has), so the snapshot covers exactly what is deleted.
        through = room.through_id
        fresh: list[bytes] = []
        for row_id, update in await self.document_bodies.updates_after(room.entity_id, room.through_id):
            if body.receive_stored(update):
                fresh.append(update)
            through = row_id
        snapshot, version = body.snapshot()
        markdown = await self._projection_text(room)
        if not await self.document_bodies.compact(room.entity_id, snapshot, markdown, through_id=through):
            raise _Gone
        body.mark_stored(version)
        if markdown != previous:
            await self._follow_up(room, previous, markdown)
        return through, markdown, fresh

    # ------------------------------------------------------------------ acknowledgements
    @staticmethod
    def _acknowledge(waiters: list[asyncio.Future[DocumentAck]], version: bytes) -> None:
        ack = DocumentAck(version=version)
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(ack)

    @staticmethod
    def _fail(waiters: list[asyncio.Future[DocumentAck]], error: BaseException) -> None:
        """Fail the pushes waiting on a store that did not commit; their edits stay in the room for the next one."""
        failure = error if isinstance(error, DomainError) else DocumentUnavailable()
        for waiter in waiters:
            if not waiter.done():
                waiter.set_exception(failure)
                waiter.exception()

    def _gone(self, room: _Room) -> None:
        logger.info("document room closed: the document no longer exists entity=%s", room.entity_id)
        self._evict(room, DocumentChange(entity_id=room.entity_id, kind="removed"))

    # ------------------------------------------------------------------ sweeping
    async def _sweep_forever(self) -> None:
        while True:
            await asyncio.sleep(self.config.sweep_s)
            try:
                await self.sweep()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - The next sweep tries again.
                logger.exception("document sweep failed")

    async def sweep(self) -> None:
        """One periodic pass: overdue projections, due compactions, idle rooms and the backlog without rooms."""
        now = self._now()
        for room in list(self._rooms.values()):
            # A busy room is skipped: whoever holds its lock is storing it already.
            if not room.ready.done() or room.closed or room.lock.locked():
                continue
            async with room.lock:
                if room.closed:
                    continue
                try:
                    await self._sweep_room(room, now)
                except _Gone:
                    self._gone(room)
                except Exception:  # noqa: BLE001 - The next sweep tries again.
                    logger.exception("document sweep failed entity=%s", room.entity_id)
        backlog = await self._db(
            lambda: self.document_bodies.backlog(
                min_updates=self.config.compact_updates, min_bytes=self.config.compact_bytes
            )
        )
        for entity_id in backlog:
            if entity_id in self._rooms:
                continue
            try:
                await self._settle_dormant(entity_id)
            except DomainError as exc:
                logger.warning("document backlog compaction skipped entity=%s: %s", entity_id, exc.message)

    async def _sweep_room(self, room: _Room, now: float) -> None:
        idle = not room.members and room.left_at is not None and now - room.left_at >= self.config.idle_grace_s
        overdue = room.stale_since is not None and (
            now - room.touched_at >= self.config.debounce_s or now - room.stale_since >= self.config.max_wait_s
        )
        if idle:
            await self._retire(room)
        elif overdue or self._compaction_due(room):
            await self._settle(room, compact=self._compaction_due(room))

    async def _settle_dormant(self, entity_id: EntityId) -> None:
        """Project and compact a document nobody has open, through a room that closes again afterwards."""
        room = await self._room(entity_id)
        async with room.lock:
            if room.closed:
                return
            try:
                room.stale_since = room.stale_since or self._now()
                await self._settle(room, compact=True)
            except _Gone:
                self._gone(room)
                return
            if not room.members and not room.waiters:
                self._evict(room, None)

    # ------------------------------------------------------------------ committed business writes
    def _on_body_changed(self, event: BodyChanged) -> None:
        room = self._rooms.get(event.entity_id)
        if room is None or room.closed:
            return
        if room.body is None:
            room.early.append(event.update)
            return
        try:
            changed = room.body.receive_stored(event.update)
        except ValidationError:
            logger.exception("committed document update could not be applied to its room entity=%s", room.entity_id)
            return
        room.backlog_rows += 1
        room.backlog_bytes += len(event.update)
        if room.backlog_since is None:
            room.backlog_since = self._now()
        if changed:
            # The business write stored its own projection, computed without this room's unstored edits.
            room.rewrite_projection = True
            self._deliver(room, DocumentChange(entity_id=room.entity_id, kind="update", update=event.update))
            self._touch(room)

    def _on_body_reset(self, event: BodyReset) -> None:
        room = self._rooms.get(event.entity_id)
        if room is not None:
            logger.info("document room reset entity=%s", event.entity_id)
            self._evict(room, DocumentChange(entity_id=event.entity_id, kind="reset"), DocumentOutOfSync())

    def _on_document_removed(self, event: DocumentRemoved) -> None:
        room = self._rooms.get(event.entity_id)
        if room is not None:
            self._gone(room)

    def _on_container_removed(self, event: ContainerRemoved) -> None:
        for room in list(self._rooms.values()):
            if room.container_id == event.world_id:
                self._gone(room)

    # ------------------------------------------------------------------ plumbing
    async def _db[T](self, work: Callable[[], Coroutine[Any, Any, T]]) -> T:
        """Run storage work in a task of its own, so it gets its own session and transaction, never the caller's.

        Reads take the same short transaction as writes: it gives them one consistent view, and the transaction
        releases the session when it ends. The work is shielded so that a cancelled caller cannot tear a commit
        apart.
        """

        async def job() -> T:
            async with self.transaction():
                return await work()

        task = asyncio.get_running_loop().create_task(job(), name="fireside-collab-db")
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            task.add_done_callback(_settled)
            raise

    def _spawn(self, coroutine: Coroutine[Any, Any, None], *, name: str) -> None:
        task = asyncio.get_running_loop().create_task(coroutine, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.error("document room task failed", exc_info=task.exception())

    @staticmethod
    def _now() -> float:
        return asyncio.get_running_loop().time()


__all__ = ["DocumentRooms"]
