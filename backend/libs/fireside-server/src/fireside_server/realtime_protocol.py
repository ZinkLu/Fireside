"""WebSocket message and event schemas."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fireside_kernel.errors import ErrorCode
from fireside_kernel.ids import AuthoringSessionId
from pydantic import BaseModel, Field, RootModel
from pydantic.json_schema import models_json_schema

from fireside_server.authoring_replies import REPLY_ID_PATTERN, AuthoringMessageIn, ReplyState

#: Clients choose subscription identifiers per connection.
SUB_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"

#: Close codes: 4400 protocol error, 4401 authentication failure, 4403 blocked origin, 1013 queue overflow.
CLOSE_PROTOCOL = 4400
CLOSE_AUTH = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_OVERLOADED = 1013


class RealtimeTopic(BaseModel):
    kind: Literal["game", "world", "authoring"]
    id: str = Field(min_length=1, max_length=64)


class RealtimeAuth(BaseModel):
    """Authenticate a newly opened connection."""

    type: Literal["auth"]
    token: str | None = Field(default=None, max_length=512)


class RealtimeSubscribe(BaseModel):
    """Subscribe to a topic and optionally resume from a cursor."""

    type: Literal["subscribe"]
    sub: str = Field(pattern=SUB_PATTERN)
    topic: RealtimeTopic
    cursor: str | None = Field(default=None, max_length=64)


class RealtimeUnsubscribe(BaseModel):
    type: Literal["unsubscribe"]
    sub: str = Field(pattern=SUB_PATTERN)


class RealtimeAuthoringSend(BaseModel):
    """Request an idempotent authoring reply that continues across reconnects."""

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


class RealtimeReady(BaseModel):
    """The connection is authenticated."""

    type: Literal["ready"]
    boot_id: str


class RealtimeSubscribed(BaseModel):
    type: Literal["subscribed"]
    sub: str


class RealtimeEvent(BaseModel):
    """An authorized data frame for a subscription."""

    type: Literal["event"]
    sub: str
    id: str | None = None
    event: str
    data: dict[str, Any]  # The envelope identifies the resource and timestamp. Payload depends on event type.


class RealtimeResync(BaseModel):
    """The cursor expired and a new snapshot is required."""

    type: Literal["resync"]
    sub: str
    reason: Literal["evicted", "restarted"]


class RealtimeAccepted(BaseModel):
    """The server accepted an asynchronous request."""

    type: Literal["accepted"]
    reply_id: str
    reply: ReplyState


class RealtimeError(BaseModel):
    """A protocol or application error."""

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
    """Return the schemas included in the published contract."""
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
