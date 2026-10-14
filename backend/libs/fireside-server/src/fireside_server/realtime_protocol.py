"""实时连接的消息契约（30-contracts/02-realtime.md）。

线上每条 WebSocket 消息是一个 JSON 对象，按 ``type`` 区分。这些模型同时用于校验客户端消息和导出契约：
``app.py`` 把它们并入 OpenAPI 的 ``components.schemas``，前端 ``pnpm gen:api`` 据此生成类型，``check:api`` 守护漂移。
各事件 ``data`` 的形状随事件而定（见契约文档的事件清单），这里只约束外层。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fireside_kernel.errors import ErrorCode
from fireside_kernel.ids import AuthoringSessionId, SeatId
from pydantic import BaseModel, Field, RootModel
from pydantic.json_schema import models_json_schema

from fireside_server.authoring_replies import REPLY_ID_PATTERN, AuthoringMessageIn, ReplyState

#: 连接内的订阅号由客户端给出。
SUB_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"

#: 关闭码：4400 协议错误（第一条不是认证）· 4401 认证失败 · 4403 页面来源不被允许 · 1013 待发帧过多（带游标重连）。
CLOSE_PROTOCOL = 4400
CLOSE_AUTH = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_OVERLOADED = 1013


class RealtimeTopic(BaseModel):
    kind: Literal["channel", "world", "authoring"]
    id: str = Field(min_length=1, max_length=64)


# ------------------------------------------------------------------ 客户端 → 服务端
class RealtimeAuth(BaseModel):
    """连接建立后的第一条消息。``token`` 为访问口令或客人令牌；本机未设口令时可为空。"""

    type: Literal["auth"]
    token: str | None = Field(default=None, max_length=512)


class RealtimeSubscribe(BaseModel):
    """订阅一个话题。同一个 ``sub`` 再订阅即替换（例如切换视角）。``cursor`` 是这个订阅上次收到的帧 id。"""

    type: Literal["subscribe"]
    sub: str = Field(pattern=SUB_PATTERN)
    topic: RealtimeTopic
    as_seat: SeatId | None = None
    cursor: str | None = Field(default=None, max_length=64)


class RealtimeUnsubscribe(BaseModel):
    type: Literal["unsubscribe"]
    sub: str = Field(pattern=SUB_PATTERN)


class RealtimeAuthoringSend(BaseModel):
    """让创作助手回复一条消息；在后台生成，断开连接不会打断。同一个 ``reply_id`` 再发不会再生成。"""

    type: Literal["authoring.send"]
    reply_id: str = Field(pattern=REPLY_ID_PATTERN)
    session_id: AuthoringSessionId
    message: AuthoringMessageIn


class RealtimeAuthoringCancel(BaseModel):
    type: Literal["authoring.cancel"]
    reply_id: str = Field(pattern=REPLY_ID_PATTERN)


ClientMessage = Annotated[
    RealtimeAuth | RealtimeSubscribe | RealtimeUnsubscribe | RealtimeAuthoringSend | RealtimeAuthoringCancel,
    Field(discriminator="type"),
]


class RealtimeClientMessage(RootModel[ClientMessage]):
    pass


# ------------------------------------------------------------------ 服务端 → 客户端
class RealtimeReady(BaseModel):
    """认证通过。``boot_id`` 每次进程启动都不同：变了说明续传缓冲已清空。"""

    type: Literal["ready"]
    boot_id: str


class RealtimeSubscribed(BaseModel):
    type: Literal["subscribed"]
    sub: str


class RealtimeEvent(BaseModel):
    """一帧事件。``id`` 是续传游标；没有 ``id`` 的帧不进缓冲（如助手回复的累计正文、订阅快照）。"""

    type: Literal["event"]
    sub: str
    id: str | None = None
    event: str
    data: dict[str, Any]  # 开放形状：外层信封 {ts, channel_id|world_id|session_id, …, payload}，payload 随事件而定


class RealtimeResync(BaseModel):
    """游标已不在缓冲里（过期或进程重启）：客户端须重新读取这个订阅涉及的数据。"""

    type: Literal["resync"]
    sub: str
    reason: Literal["evicted", "restarted"]


class RealtimeAccepted(BaseModel):
    """``authoring.send`` 已登记（或重发的同一条早已登记）。"""

    type: Literal["accepted"]
    reply_id: str
    reply: ReplyState


class RealtimeError(BaseModel):
    """某条消息处理失败；带上对应的 ``sub`` 或 ``reply_id``。连接保持。"""

    type: Literal["error"]
    code: ErrorCode
    detail: str
    sub: str | None = None
    reply_id: str | None = None


class RealtimeHeartbeat(BaseModel):
    type: Literal["heartbeat"]


ServerMessage = Annotated[
    RealtimeReady
    | RealtimeSubscribed
    | RealtimeEvent
    | RealtimeResync
    | RealtimeAccepted
    | RealtimeError
    | RealtimeHeartbeat,
    Field(discriminator="type"),
]


class RealtimeServerMessage(RootModel[ServerMessage]):
    pass


def contract_schemas() -> dict[str, Any]:
    """并入 OpenAPI ``components.schemas`` 的定义（键为模型名）。"""
    _, top = models_json_schema(
        [(RealtimeClientMessage, "validation"), (RealtimeServerMessage, "serialization")],
        ref_template="#/components/schemas/{model}",
    )
    return top.get("$defs", {})


__all__ = [
    "CLOSE_AUTH",
    "CLOSE_FORBIDDEN",
    "CLOSE_OVERLOADED",
    "CLOSE_PROTOCOL",
    "RealtimeAccepted",
    "RealtimeAuth",
    "RealtimeAuthoringCancel",
    "RealtimeAuthoringSend",
    "RealtimeClientMessage",
    "RealtimeError",
    "RealtimeEvent",
    "RealtimeHeartbeat",
    "RealtimeReady",
    "RealtimeResync",
    "RealtimeServerMessage",
    "RealtimeSubscribe",
    "RealtimeSubscribed",
    "RealtimeTopic",
    "RealtimeUnsubscribe",
    "contract_schemas",
]
