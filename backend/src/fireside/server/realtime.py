"""Authenticated, multiplexed WebSocket connection."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import TYPE_CHECKING, Any

from fastapi import WebSocket, WebSocketDisconnect
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, ValidationError, VisibilityDenied
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside.server.broadcaster import Frame, Subscription, Topic, Viewer
from fireside.server.deps import authenticate, seat_of
from fireside.server.guards import host_allowed, origin_allowed
from fireside.server.realtime_protocol import (
    CLOSE_AUTH,
    CLOSE_FORBIDDEN,
    CLOSE_OVERLOADED,
    CLOSE_PROTOCOL,
    RealtimeAccepted,
    RealtimeAuth,
    RealtimeAuthoringCancel,
    RealtimeAuthoringSend,
    RealtimeClientMessage,
    RealtimeError,
    RealtimeReady,
    RealtimeResync,
    RealtimeSubscribe,
    RealtimeSubscribed,
    RealtimeUnsubscribe,
)
from fireside.store.orm.session import close_current_session
from fireside_models.ids import AuthoringSessionId, GameId, WorldId

if TYPE_CHECKING:
    from fireside.server.container import ServerContainer
    from fireside_models.access import Principal

logger = logging.getLogger(__name__)

_Outgoing = tuple[Subscription, Frame] | dict[str, Any]


class _Closed(Exception):
    """Connection closure signal."""


class Connection:
    """Own the subscriptions, outgoing queue and writer for a connection."""

    def __init__(self, ws: WebSocket, c: ServerContainer) -> None:
        self.ws, self.c = ws, c
        self.cfg = c.config.server.realtime
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue[_Outgoing | None] = asyncio.Queue(maxsize=self.cfg.queue_max)
        self.subs: dict[str, Subscription] = {}
        self.principal: Principal | None = None
        self.overloaded = False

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
        from fireside.authoring.service.authoring import AuthoringService

        await (await self.c.load(AuthoringService)).get_session(AuthoringSessionId(topic_id))
        return Viewer()

    async def _subscribe(self, msg: RealtimeSubscribe) -> None:
        if msg.sub not in self.subs and len(self.subs) >= self.cfg.max_subscriptions:
            raise ValidationError("Subscription limit exceeded", {"limit": self.cfg.max_subscriptions})
        view = await self._topic_view(msg)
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

    async def _authoring_send(self, msg: RealtimeAuthoringSend) -> None:
        self._owner_view()
        from fireside.authoring.service.authoring import AuthoringService

        await (await self.c.load(AuthoringService)).get_session(msg.session_id)
        await close_current_session()
        state = self.c.replies.start(self.c, msg.reply_id, msg.session_id, msg.message)
        self.send(RealtimeAccepted(type="accepted", reply_id=msg.reply_id, reply=state))


async def serve(ws: WebSocket, c: ServerContainer) -> None:
    await Connection(ws, c).run()


__all__ = ["Connection", "origin_allowed", "serve"]
