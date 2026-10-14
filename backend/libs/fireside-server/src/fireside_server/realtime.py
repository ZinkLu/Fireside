"""实时连接（15-server.md §4.7，30-contracts/02-realtime.md）：一个浏览器标签页一条 WebSocket，多路复用全部话题。

一条连接的生命周期：

1. 握手：校验 ``Origin``（浏览器总会带）：只接受同源页面或 ``server.realtime.allowed_origins``，否则以 4403 关闭。
   本机未设口令时回环来源即拥有者，这一步挡住其他网站的页面借用户的浏览器连进来；
2. 认证：第一条消息必须是 ``auth``，与 HTTP 的 Bearer 同一套判定；失败以 4401 关闭；
3. 订阅：每个 ``subscribe`` 各自裁决视角（拥有者的 as_seat / 客人绑定的席位）；带游标则先补发缓冲里错过的帧，
   补不齐回 ``resync``；
4. 创作助手：``authoring.send`` 交给后台任务（``authoring_replies``），连接断开不打断；
5. 写任务按各订阅的视角渲染帧；空闲时发心跳；待发消息超过上限即以 1013 断开，客户端带游标重连。

每条消息处理完都关闭当前数据库会话：连接是长任务，不能一直占着会话。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import WebSocket, WebSocketDisconnect
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, ValidationError, VisibilityDenied
from fireside_kernel.ids import AuthoringSessionId, ChannelId, SeatId, WorldId
from fireside_store import close_current_session
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside_server.broadcaster import Frame, Subscription, Topic, Viewer
from fireside_server.deps import View, authenticate, ensure_view_channel, view_for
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
    RealtimeError,
    RealtimeReady,
    RealtimeResync,
    RealtimeSubscribe,
    RealtimeSubscribed,
    RealtimeUnsubscribe,
)

if TYPE_CHECKING:
    from fireside_access.domain.model import Principal, Session

    from fireside_server.container import Container

logger = logging.getLogger(__name__)

_Outgoing = tuple[Subscription, Frame] | dict[str, Any]


def origin_allowed(origin: str | None, host: str | None, allowed: list[str]) -> bool:
    """浏览器发起的连接必须来自同源页面（或配置允许的来源）；非浏览器客户端不带 Origin。"""
    if origin is None:
        return True
    if origin in allowed:
        return True
    netloc = urlsplit(origin).netloc
    return bool(host) and netloc.lower() == (host or "").lower()


class _Closed(Exception):
    """客户端已断开（或协议要求关闭）。"""


class Connection:
    """一条 WebSocket。读循环处理客户端消息，写任务发出控制消息与帧；本对象也是订阅的 ``FrameSink``。"""

    def __init__(self, ws: WebSocket, c: Container) -> None:
        self.ws, self.c = ws, c
        self.cfg = c.config.server.realtime
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue[_Outgoing | None] = asyncio.Queue(maxsize=self.cfg.queue_max)
        self.subs: dict[str, Subscription] = {}
        self.principal: Principal | None = None
        self.session: Session | None = None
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
        """不进缓冲的事件（没有 id），例如订阅快照。"""
        self._enqueue({"type": "event", "sub": sub.key, "event": name, "data": data})

    # -------------------------------------------------------------- 生命周期
    async def run(self) -> None:
        origin = self.ws.headers.get("origin")
        await self.ws.accept()
        if not origin_allowed(origin, self.ws.headers.get("host"), self.cfg.allowed_origins):
            logger.warning("realtime connection refused: origin %s not allowed", origin)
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
            await self._refuse(CLOSE_AUTH, ErrorCode.E_AUTH_REQUIRED, "连接后没有及时认证")
            return False
        except PydanticValidationError:
            await self._refuse(CLOSE_PROTOCOL, ErrorCode.E_VALIDATION, "第一条消息必须是认证")
            return False
        host = self.ws.client.host if self.ws.client else ""
        try:
            auth = await authenticate(self.c, authorization=f"Bearer {msg.token}" if msg.token else None, host=host)
        except DomainError as exc:
            await self._refuse(CLOSE_AUTH, exc.code, exc.message)
            return False
        finally:
            await close_current_session()
        self.principal, self.session = auth.principal, auth.session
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
                    continue  # 已退订或被同号订阅替换
                data = frame.render(sub.view)
                if data is None:
                    continue
                out: dict[str, Any] = {"type": "event", "sub": sub.key, "event": frame.name, "data": data}
                if frame.id:
                    out["id"] = frame.id
                await self._send(out)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 写失败（连接已断）只结束这条连接
            logger.debug("realtime writer stopped", exc_info=True)
            with contextlib.suppress(Exception):
                await self.ws.close()

    async def _send(self, message: dict[str, Any]) -> None:
        await self.ws.send_text(json.dumps(message, ensure_ascii=False, default=str))

    # -------------------------------------------------------------- 客户端消息
    async def _read_loop(self) -> None:
        while True:
            raw = await self._receive_text()
            try:
                msg = RealtimeClientMessage.model_validate_json(raw).root
            except PydanticValidationError:
                self.send(RealtimeError(type="error", code=ErrorCode.E_VALIDATION, detail="消息格式不对"))
                continue
            sub = msg.sub if isinstance(msg, (RealtimeSubscribe, RealtimeUnsubscribe)) else None
            reply_id = msg.reply_id if isinstance(msg, (RealtimeAuthoringSend, RealtimeAuthoringCancel)) else None
            try:
                await self._dispatch(msg)
            except DomainError as exc:
                self.send(RealtimeError(type="error", code=exc.code, detail=exc.message, sub=sub, reply_id=reply_id))
            except Exception:  # noqa: BLE001 - 单条消息失败不断开连接，也不泄漏内部异常
                logger.exception("realtime message failed type=%s", msg.type)
                self.send(
                    RealtimeError(
                        type="error", code=ErrorCode.E_INTERNAL, detail="处理失败", sub=sub, reply_id=reply_id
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
            self._author_view()
            if self.c.replies.owns(msg.reply_id) is None:
                raise NotFound("回复", msg.reply_id)
            self.c.replies.cancel(msg.reply_id)
        # 重复的 auth：已认证，忽略

    def _author_view(self) -> None:
        if self.principal is None or self.principal.kind == "guest":
            raise VisibilityDenied("先回到作者视图")

    async def _view(self, as_seat: SeatId | None, channel_id: ChannelId | None) -> View:
        if self.principal is None:
            raise VisibilityDenied("尚未认证")
        return await view_for(self.c, self.principal, self.session, as_seat, channel_id)

    async def _topic_view(self, msg: RealtimeSubscribe) -> View:
        """订阅前的裁决：话题存在、视角看得到它。"""
        kind, topic_id = msg.topic.kind, msg.topic.id
        repos = self.c.repos
        if kind == "channel":
            channel_id = ChannelId(topic_id)
            if await repos.channels.get(channel_id) is None:
                raise NotFound("channel", channel_id)
            view = await self._view(msg.as_seat, channel_id)
            ensure_view_channel(view, channel_id)
            return view
        if kind == "world":
            world_id = WorldId(topic_id)
            if await repos.worlds.get(world_id) is None:
                raise NotFound("world", world_id)
            view = await self._view(msg.as_seat, None)
            channel = await repos.channels.get(view.channel_id) if view.channel_id else None
            if not view.is_author and (channel is None or channel.world_id != world_id):
                raise VisibilityDenied("这个世界不在你的视角里")
            return view
        self._author_view()
        from fireside_authoring.application import AuthoringService

        await (await self.c.load(AuthoringService)).get_session(AuthoringSessionId(topic_id))
        return await self._view(None, None)

    async def _subscribe(self, msg: RealtimeSubscribe) -> None:
        if msg.sub not in self.subs and len(self.subs) >= self.cfg.max_subscriptions:
            raise ValidationError("同时订阅的内容太多", {"limit": self.cfg.max_subscriptions})
        view = await self._topic_view(msg)
        kind, topic_id = msg.topic.kind, msg.topic.id
        topic: Topic = (kind, topic_id)
        old = self.subs.pop(msg.sub, None)
        if old is not None:
            self.c.broadcaster.detach(old)
        sub = Subscription(
            key=msg.sub,
            topic=topic,
            view=Viewer(is_author=view.is_author, seat_id=view.seat_id, entity_id=view.entity_id),
            sink=self,
        )
        self.subs[msg.sub] = sub
        # 登记、确认、补发、快照之间没有 await：之后的实时帧（经 call_soon_threadsafe）必然排在它们后面。
        backlog = self.c.broadcaster.attach(sub, msg.cursor)
        self.send(RealtimeSubscribed(type="subscribed", sub=msg.sub))
        if backlog.resync is not None:
            self.send(RealtimeResync(type="resync", sub=msg.sub, reason=backlog.resync))
        for frame in backlog.frames:
            self._enqueue((sub, frame))
        if kind == "authoring":
            self._snapshot(sub, AuthoringSessionId(topic_id))

    def _snapshot(self, sub: Subscription, session_id: AuthoringSessionId) -> None:
        """这段对话最近一次回复的当前状态：断线期间错过的累计正文由它补齐。"""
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
        self._author_view()
        from fireside_authoring.application import AuthoringService

        await (await self.c.load(AuthoringService)).get_session(msg.session_id)
        await close_current_session()
        state = self.c.replies.start(self.c, msg.reply_id, msg.session_id, msg.message)
        self.send(RealtimeAccepted(type="accepted", reply_id=msg.reply_id, reply=state))


async def serve(ws: WebSocket, c: Container) -> None:
    await Connection(ws, c).run()


__all__ = ["Connection", "origin_allowed", "serve"]
