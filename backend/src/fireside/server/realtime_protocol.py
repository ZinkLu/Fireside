"""WebSocket message and event schemas."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fireside_kernel.errors import ErrorCode
from pydantic import BaseModel, Field, RootModel
from pydantic.json_schema import models_json_schema

from fireside.models.ids import AuthoringSessionId, EntityId
from fireside.server.authoring_replies import REPLY_ID_PATTERN, AuthoringMessageIn, ReplyState

#: Clients choose subscription identifiers per connection.
SUB_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"

#: Loro updates and version vectors travel as standard base64 text inside JSON frames.
BASE64_PATTERN = r"^[A-Za-z0-9+/]*={0,2}$"

#: Upper bound of one base64-encoded Loro update or snapshot sent by a client (about 12 MiB decoded).
MAX_DOC_PAYLOAD = 16 * 1024 * 1024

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


class RealtimeDocSubscribe(BaseModel):
    """Join a document's collaboration room.

    `version` is the client's encoded Loro version vector, base64; the server answers with `doc.sync` carrying what
    the client lacks. Without a version the client receives a full snapshot. The client then sends, as `doc.update`,
    whatever it has beyond the stored version that `doc.sync` reports.
    """

    type: Literal["doc.subscribe"]
    sub: str = Field(pattern=SUB_PATTERN)
    entity_id: EntityId
    version: str | None = Field(default=None, max_length=MAX_DOC_PAYLOAD, pattern=BASE64_PATTERN)


class RealtimeDocUpdate(BaseModel):
    """A Loro update the client made, base64. `seq` increases per subscription and is echoed by `doc.ack`."""

    type: Literal["doc.update"]
    sub: str = Field(pattern=SUB_PATTERN)
    seq: int = Field(ge=0)
    update: str = Field(min_length=1, max_length=MAX_DOC_PAYLOAD, pattern=BASE64_PATTERN)


ClientMessage = Annotated[
    RealtimeAuth
    | RealtimeSubscribe
    | RealtimeUnsubscribe
    | RealtimeAuthoringSend
    | RealtimeAuthoringCancel
    | RealtimeDocSubscribe
    | RealtimeDocUpdate,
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


class RealtimeDocSync(BaseModel):
    """The answer to `doc.subscribe`: the operations the client lacks and the version the server has stored durably,
    both base64."""

    type: Literal["doc.sync"]
    sub: str
    update: str
    version: str


class RealtimeDocChange(BaseModel):
    """Operations another editor or a server-side write added to the document, base64."""

    type: Literal["doc.change"]
    sub: str
    update: str


class RealtimeDocAck(BaseModel):
    """Every `doc.update` up to `seq` is stored durably; `version` is the stored version it reached, base64."""

    type: Literal["doc.ack"]
    sub: str
    seq: int
    version: str


class RealtimeDocReset(BaseModel):
    """The stored body was replaced (a module rewrite restored to its original): discard local state and subscribe
    again without a version."""

    type: Literal["doc.reset"]
    sub: str


class RealtimeError(BaseModel):
    """A protocol or application error.

    For document subscriptions `fatal` says whether retrying can succeed: a fatal error ends the subscription and the
    client stops retrying; otherwise the client subscribes again with its version. `seq` names the `doc.update` that
    failed.
    """

    type: Literal["error"]
    code: ErrorCode
    detail: str
    sub: str | None = None
    reply_id: str | None = None
    seq: int | None = None
    fatal: bool | None = None


class RealtimeHeartbeat(BaseModel):
    type: Literal["heartbeat"]


ServerMessage = Annotated[
    RealtimeReady
    | RealtimeSubscribed
    | RealtimeEvent
    | RealtimeResync
    | RealtimeAccepted
    | RealtimeDocSync
    | RealtimeDocChange
    | RealtimeDocAck
    | RealtimeDocReset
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
    "BASE64_PATTERN",
    "CLOSE_AUTH",
    "CLOSE_FORBIDDEN",
    "CLOSE_OVERLOADED",
    "CLOSE_PROTOCOL",
    "MAX_DOC_PAYLOAD",
    "RealtimeAccepted",
    "RealtimeAuth",
    "RealtimeAuthoringCancel",
    "RealtimeAuthoringSend",
    "RealtimeClientMessage",
    "RealtimeDocAck",
    "RealtimeDocChange",
    "RealtimeDocReset",
    "RealtimeDocSubscribe",
    "RealtimeDocSync",
    "RealtimeDocUpdate",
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
