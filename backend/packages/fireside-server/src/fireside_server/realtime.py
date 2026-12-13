"""Authenticated, multiplexed WebSocket connection."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import itertools
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fastapi import WebSocket, WebSocketDisconnect
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, ValidationError, VisibilityDenied
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside_editor.collab import DocumentCollab, DocumentOutOfSync
from fireside_models.ids import AuthoringSessionId, EntityId, GameId, WorldId
from fireside_server.broadcaster import Frame, Subscription, Topic, Viewer
from fireside_server.deps import authenticate, seat_of
from fireside_server.guards import host_allowed, origin_allowed
from fireside_server.realtime_protocol import (
    CLOSE_AUTH,
    CLOSE_FORBIDDEN,
    CLOSE_OVERLOADED,
    CLOSE_PROTOCOL,
    RealtimeAccepted,
    RealtimeAuth,
    RealtimeAuthoringCancel,
    RealtimeAuthoringSend,
    RealtimeClientMessage,
    RealtimeDocAck,
    RealtimeDocChange,
    RealtimeDocReset,
    RealtimeDocSubscribe,
    RealtimeDocSync,
    RealtimeDocUpdate,
    RealtimeError,
    RealtimeReady,
    RealtimeResync,
    RealtimeSubscribe,
    RealtimeSubscribed,
    RealtimeUnsubscribe,
)
from fireside_store.orm.session import close_current_session

if TYPE_CHECKING:
    from fireside_models.access import Principal
    from fireside_models.collab import DocumentChange
    from fireside_server.container import ServerContainer

logger = logging.getLogger(__name__)

_Outgoing = tuple[Subscription, Frame] | dict[str, Any]

#: How long a closing connection waits for the edits it already handed to a document room to be stored.
_DOC_DRAIN_S = 10.0

#: Connection identifiers for document room membership, unique within the process.
_connection_ids = itertools.count(1)


class _Closed(Exception):
    """Connection closure signal."""


#: Document errors that retrying cannot fix: malformed requests and payloads, deleted documents and missing rights.
_FATAL_DOC_ERRORS = frozenset(
    {
        ErrorCode.E_VALIDATION,
        ErrorCode.E_PAYLOAD_TOO_LARGE,
        ErrorCode.E_NOT_FOUND,
        ErrorCode.E_VISIBILITY_DENIED,
        ErrorCode.E_AUTH_REQUIRED,
    }
)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("Invalid base64 payload") from exc


@dataclass(eq=False)
class _DocSub:
    """One document subscription: its room membership and the edits it handed to the room."""

    key: str
    entity_id: EntityId
    member: str
    #: Resolved once at subscribe time, so a push reaches the room without suspending first.
    collab: DocumentCollab
    inflight: set[asyncio.Task[None]] = field(default_factory=set)


class Connection:
    """Own the subscriptions, outgoing queue and writer for a connection."""

    def __init__(self, ws: WebSocket, c: ServerContainer) -> None:
        self.ws, self.c = ws, c
        self.cfg = c.config.server.realtime
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue[_Outgoing | None] = asyncio.Queue(maxsize=self.cfg.queue_max)
        self.subs: dict[str, Subscription] = {}
        self.docs: dict[str, _DocSub] = {}
        self.principal: Principal | None = None
        self.overloaded = False
        self.id = next(_connection_ids)
        self._members = itertools.count(1)
        self._departures: set[asyncio.Task[None]] = set()

    # -------------------------------------------------------------- FrameSink
    def push(self, sub: Subscription, frame: Frame) -> None:
        if self.subs.get(sub.key) is sub:
            self._enqueue((sub, frame))

    def _enqueue(self, item: _Outgoing) -> None:
        if self.overloaded:
            return
        if self.queue.full():
            logger.info("realtime connection overloaded; closing (pending=%d)", self.queue.qsize())
            self.overloaded = True
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(None)
            return
        self.queue.put_nowait(item)

    def send(self, message: BaseModel) -> None:
        self._enqueue(message.model_dump(mode="json", exclude_none=True))

    def send_event(self, sub: Subscription, name: str, data: dict[str, Any]) -> None:
        """Render the frame for this subscription before sending it."""
        self._enqueue({"type": "event", "sub": sub.key, "event": name, "data": data})

    async def run(self) -> None:
        origin = self.ws.headers.get("origin")
        host = self.ws.headers.get("host")
        await self.ws.accept()
        # Validate Host against DNS rebinding and Origin against cross-site WebSocket access.
        if not host_allowed(host, self.c.config) or not origin_allowed(origin, host, self.c.config):
            logger.warning("realtime connection refused: origin %s host %s not allowed", origin, host)
            await self.ws.close(code=CLOSE_FORBIDDEN, reason="origin not allowed")
            return
        if not await self._authenticate():
            return
        writer = asyncio.create_task(self._write_loop(), name="fireside-realtime-writer")
        try:
            self.send(RealtimeReady(type="ready", boot_id=self.c.broadcaster.boot_id))
            await self._read_loop()
        except (_Closed, WebSocketDisconnect):
            pass
        finally:
            writer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await writer
            for sub in self.subs.values():
                self.c.broadcaster.detach(sub)
            self.subs.clear()
            for key in list(self.docs):
                self._drop_doc(key)
            if self._departures:
                await asyncio.wait(list(self._departures), timeout=_DOC_DRAIN_S)
            await close_current_session()
            logger.info("realtime connection closed principal=%s", self.principal.id if self.principal else None)

    async def _receive_text(self) -> str:
        message = await self.ws.receive()
        if message["type"] == "websocket.disconnect":
            raise _Closed
        text = message.get("text")
        if text is None:
            data = message.get("bytes") or b""
            return data.decode("utf-8", errors="replace")
        return text

    async def _authenticate(self) -> bool:
        try:
            raw = await asyncio.wait_for(self._receive_text(), timeout=self.cfg.auth_timeout_s)
            msg = RealtimeAuth.model_validate_json(raw)
        except _Closed:
            return False
        except TimeoutError:
            await self._refuse(CLOSE_AUTH, ErrorCode.E_AUTH_REQUIRED, "Authentication timed out")
            return False
        except PydanticValidationError:
            await self._refuse(CLOSE_PROTOCOL, ErrorCode.E_VALIDATION, "Authenticate in the first message")
            return False
        host = self.ws.client.host if self.ws.client else ""
        forwarded_for = self.ws.headers.get("x-forwarded-for")
        proxied = bool(forwarded_for or self.ws.headers.get("x-forwarded-host"))
        try:
            auth = await authenticate(
                self.c,
                authorization=f"Bearer {msg.token}" if msg.token else None,
                host=host,
                proxied=proxied,
                forwarded_for=forwarded_for,
            )
        except DomainError as exc:
            await self._refuse(CLOSE_AUTH, exc.code, exc.message)
            return False
        finally:
            await close_current_session()
        self.principal = auth.principal
        logger.info("realtime connection ready principal=%s kind=%s", auth.principal.id, auth.principal.kind)
        return True

    async def _refuse(self, code: int, error: ErrorCode, detail: str) -> None:
        with contextlib.suppress(Exception):
            await self.ws.send_text(
                json.dumps({"type": "error", "code": error.value, "detail": detail}, ensure_ascii=False)
            )
            await self.ws.close(code=code)

    async def _write_loop(self) -> None:
        try:
            while True:
                try:
                    item = await asyncio.wait_for(self.queue.get(), timeout=self.cfg.heartbeat_s)
                except TimeoutError:
                    await self._send({"type": "heartbeat"})
                    continue
                if item is None:
                    await self.ws.close(code=CLOSE_OVERLOADED, reason="too many pending messages")
                    return
                if isinstance(item, dict):
                    await self._send(item)
                    continue
                sub, frame = item
                if self.subs.get(sub.key) is not sub:
                    continue  # A later subscription reused this ID, or its owner unsubscribed.
                data = frame.render(sub.view)
                if data is None:
                    continue
                out: dict[str, Any] = {"type": "event", "sub": sub.key, "event": frame.name, "data": data}
                if frame.id:
                    out["id"] = frame.id
                await self._send(out)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - A failed write closes only the affected connection.
            logger.debug("realtime writer stopped", exc_info=True)
            with contextlib.suppress(Exception):
                await self.ws.close()

    async def _send(self, message: dict[str, Any]) -> None:
        await self.ws.send_text(json.dumps(message, ensure_ascii=False, default=str))

    async def _read_loop(self) -> None:
        while True:
            raw = await self._receive_text()
            try:
                msg = RealtimeClientMessage.model_validate_json(raw).root
            except PydanticValidationError:
                self.send(RealtimeError(type="error", code=ErrorCode.E_VALIDATION, detail="Invalid message"))
                continue
            sub = msg.sub if isinstance(msg, (RealtimeSubscribe, RealtimeUnsubscribe)) else None
            reply_id = msg.reply_id if isinstance(msg, (RealtimeAuthoringSend, RealtimeAuthoringCancel)) else None
            if isinstance(msg, (RealtimeDocSubscribe, RealtimeDocUpdate)):
                try:
                    await self._dispatch_doc(msg)
                finally:
                    await close_current_session()
                continue
            try:
                await self._dispatch(msg)
            except DomainError as exc:
                self.send(RealtimeError(type="error", code=exc.code, detail=exc.message, sub=sub, reply_id=reply_id))
            except Exception:  # noqa: BLE001 - Isolate message failure without exposing internal errors.
                logger.exception("realtime message failed type=%s", msg.type)
                self.send(
                    RealtimeError(
                        type="error", code=ErrorCode.E_INTERNAL, detail="Request failed", sub=sub, reply_id=reply_id
                    )
                )
            finally:
                await close_current_session()

    async def _dispatch(
        self,
        msg: RealtimeAuth | RealtimeSubscribe | RealtimeUnsubscribe | RealtimeAuthoringSend | RealtimeAuthoringCancel,
    ) -> None:
        if isinstance(msg, RealtimeSubscribe):
            await self._subscribe(msg)
        elif isinstance(msg, RealtimeUnsubscribe):
            old = self.subs.pop(msg.sub, None)
            if old is not None:
                self.c.broadcaster.detach(old)
            self._drop_doc(msg.sub)
        elif isinstance(msg, RealtimeAuthoringSend):
            await self._authoring_send(msg)
        elif isinstance(msg, RealtimeAuthoringCancel):
            self._owner_view()
            if self.c.replies.owns(msg.reply_id) is None:
                raise NotFound("Reply", msg.reply_id)
            self.c.replies.cancel(msg.reply_id)
        # Ignore duplicate authentication on an authenticated connection.

    def _owner_view(self) -> Principal:
        if self.principal is None or not self.principal.is_owner:
            raise VisibilityDenied("Only the owner can perform this operation")
        return self.principal

    async def _topic_view(self, msg: RealtimeSubscribe) -> Viewer:
        """Resolve the viewer's current rights for a topic."""
        kind, topic_id = msg.topic.kind, msg.topic.id
        if kind == "game":
            if self.principal is None:
                raise VisibilityDenied("Authentication required")
            seat = await seat_of(self.c, self.principal, GameId(topic_id))
            return Viewer(
                is_owner=self.principal.is_owner, seat_id=seat.id if seat else None, principal_id=self.principal.id
            )
        self._owner_view()
        if kind == "world":
            world_id = WorldId(topic_id)
            if await self.c.repos.worlds.get(world_id) is None:
                raise NotFound("world", world_id)
            return Viewer()
        from fireside_authoring.service.authoring import AuthoringService

        await (await self.c.load(AuthoringService)).get_session(AuthoringSessionId(topic_id))
        return Viewer()

    def _check_subscription_limit(self, key: str) -> None:
        taken = len(self.subs) + len(self.docs)
        if key not in self.subs and key not in self.docs and taken >= self.cfg.max_subscriptions:
            raise ValidationError("Subscription limit exceeded", {"limit": self.cfg.max_subscriptions})

    async def _subscribe(self, msg: RealtimeSubscribe) -> None:
        self._check_subscription_limit(msg.sub)
        view = await self._topic_view(msg)
        self._drop_doc(msg.sub)
        kind, topic_id = msg.topic.kind, msg.topic.id
        topic: Topic = (kind, topic_id)
        old = self.subs.pop(msg.sub, None)
        if old is not None:
            self.c.broadcaster.detach(old)
        sub = Subscription(
            key=msg.sub,
            topic=topic,
            view=view,
            sink=self,
        )
        self.subs[msg.sub] = sub
        # Subscribe, acknowledge, replay and emit the snapshot before yielding to live frame producers.
        backlog = self.c.broadcaster.attach(sub, msg.cursor)
        self.send(RealtimeSubscribed(type="subscribed", sub=msg.sub))
        if backlog.resync is not None:
            self.send(RealtimeResync(type="resync", sub=msg.sub, reason=backlog.resync))
        elif len(backlog.frames) > self.cfg.queue_max // 2:
            # A replay larger than the outbound queue would repeatedly disconnect the same client.
            # Request a fresh snapshot so resubscription can proceed without the old cursor.
            self.send(RealtimeResync(type="resync", sub=msg.sub, reason="evicted"))
        else:
            for frame in backlog.frames:
                self._enqueue((sub, frame))
        if kind == "authoring":
            self._snapshot(sub, AuthoringSessionId(topic_id))

    def _snapshot(self, sub: Subscription, session_id: AuthoringSessionId) -> None:
        """Return an initial snapshot filtered for the requesting viewer."""
        state = self.c.replies.latest(session_id)
        self.send_event(
            sub,
            "reply.snapshot",
            {
                "session_id": session_id,
                "reply_id": state.reply_id if state else None,
                "payload": state.model_dump(mode="json") if state else None,
            },
        )

    # ------------------------------------------------------------------ document collaboration
    async def _dispatch_doc(self, msg: RealtimeDocSubscribe | RealtimeDocUpdate) -> None:
        """Handle a document message; every failure is answered with an error saying whether retrying can help."""
        seq = msg.seq if isinstance(msg, RealtimeDocUpdate) else None
        try:
            if isinstance(msg, RealtimeDocSubscribe):
                await self._doc_subscribe(msg)
            else:
                self._doc_update(msg)
        except DomainError as exc:
            self._doc_failed(msg.sub, exc, seq=seq)
        except Exception:  # noqa: BLE001 - Isolate message failure without exposing internal errors.
            logger.exception("document message failed type=%s sub=%s", msg.type, msg.sub)
            self._doc_failed(msg.sub, None, seq=seq)

    def _doc_failed(self, key: str, error: DomainError | None, *, seq: int | None) -> None:
        code = error.code if error is not None else ErrorCode.E_INTERNAL
        detail = error.message if error is not None else "Request failed"
        fatal = code in _FATAL_DOC_ERRORS
        doc = self.docs.get(key)
        if fatal:
            # A fatal error ends the subscription: the client keeps its draft and stops retrying.
            logger.warning(
                "document subscription failed fatally sub=%s entity=%s code=%s detail=%s",
                key,
                doc.entity_id if doc else None,
                code.value,
                detail,
            )
            self._drop_doc(key)
        self.send(RealtimeError(type="error", code=code, detail=detail, sub=key, seq=seq, fatal=fatal))

    async def _doc_subscribe(self, msg: RealtimeDocSubscribe) -> None:
        self._owner_view()
        self._check_subscription_limit(msg.sub)
        version = _unb64(msg.version) if msg.version else None
        old = self.subs.pop(msg.sub, None)
        if old is not None:
            self.c.broadcaster.detach(old)
        self._drop_doc(msg.sub)
        collab = await self.c.resolve(DocumentCollab)
        doc = _DocSub(key=msg.sub, entity_id=msg.entity_id, member=f"ws{self.id}.{next(self._members)}", collab=collab)
        sync = await collab.join(msg.entity_id, doc.member, self._doc_listener(doc), version=version)
        # Joining added the member without suspending afterwards, so no change can be queued ahead of this sync.
        self.docs[msg.sub] = doc
        self.send(RealtimeDocSync(type="doc.sync", sub=msg.sub, update=_b64(sync.update), version=_b64(sync.version)))

    def _doc_listener(self, doc: _DocSub) -> Callable[[DocumentChange], None]:
        def deliver(change: DocumentChange) -> None:
            if self.docs.get(doc.key) is not doc:
                return
            if change.kind == "update":
                self.send(RealtimeDocChange(type="doc.change", sub=doc.key, update=_b64(change.update)))
            elif change.kind == "reset":
                # The room closed and dropped this member; the client starts over from the stored body.
                del self.docs[doc.key]
                self.send(RealtimeDocReset(type="doc.reset", sub=doc.key))
            else:
                del self.docs[doc.key]
                logger.info("document subscription ended: document removed sub=%s entity=%s", doc.key, doc.entity_id)
                self.send(
                    RealtimeError(
                        type="error",
                        code=ErrorCode.E_NOT_FOUND,
                        detail="The document no longer exists",
                        sub=doc.key,
                        fatal=True,
                    )
                )

        return deliver

    def _doc_update(self, msg: RealtimeDocUpdate) -> None:
        doc = self.docs.get(msg.sub)
        if doc is None:
            raise DocumentOutOfSync
        update = _unb64(msg.update)
        # Rooms import an update before their first suspension, so tasks started in arrival order apply edits in
        # that order while their acknowledgements, which wait for a commit, overlap.
        task = self.loop.create_task(self._doc_push(doc, msg.seq, update), name="fireside-realtime-doc-push")
        doc.inflight.add(task)
        task.add_done_callback(doc.inflight.discard)

    async def _doc_push(self, doc: _DocSub, seq: int, update: bytes) -> None:
        try:
            ack = await doc.collab.push(doc.entity_id, update, member=doc.member)
        except asyncio.CancelledError:
            raise
        except DomainError as exc:
            if self.docs.get(doc.key) is doc:
                self._doc_failed(doc.key, exc, seq=seq)
            return
        except Exception:  # noqa: BLE001 - The client resynchronises; the failure is logged here.
            logger.exception("document update failed sub=%s entity=%s seq=%d", doc.key, doc.entity_id, seq)
            if self.docs.get(doc.key) is doc:
                self._doc_failed(doc.key, None, seq=seq)
            return
        if self.docs.get(doc.key) is doc:
            self.send(RealtimeDocAck(type="doc.ack", sub=doc.key, seq=seq, version=_b64(ack.version)))

    def _drop_doc(self, key: str) -> None:
        """End a document subscription; the room membership ends once the edits it already accepted are stored."""
        doc = self.docs.pop(key, None)
        if doc is None:
            return
        task = self.loop.create_task(self._depart(doc), name="fireside-realtime-doc-leave")
        self._departures.add(task)
        task.add_done_callback(self._departures.discard)

    async def _depart(self, doc: _DocSub) -> None:
        if doc.inflight:
            await asyncio.wait(list(doc.inflight), timeout=_DOC_DRAIN_S)
        try:
            await doc.collab.leave(doc.entity_id, doc.member)
        except Exception:  # noqa: BLE001 - Leaving is best effort; the room's idle sweep cleans up.
            logger.exception("document leave failed entity=%s member=%s", doc.entity_id, doc.member)

    async def _authoring_send(self, msg: RealtimeAuthoringSend) -> None:
        self._owner_view()
        from fireside_authoring.service.authoring import AuthoringService

        await (await self.c.load(AuthoringService)).get_session(msg.session_id)
        await close_current_session()
        state = self.c.replies.start(self.c, msg.reply_id, msg.session_id, msg.message)
        self.send(RealtimeAccepted(type="accepted", reply_id=msg.reply_id, reply=state))


async def serve(ws: WebSocket, c: ServerContainer) -> None:
    await Connection(ws, c).run()


__all__ = ["Connection", "origin_allowed", "serve"]
