"""Stream and retain authoring replies across client reconnects."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from fireside_agents.drafts import parse_partial
from fireside_authoring.domain.model import AuthoringMode, MessageResult
from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.ids import AuthoringSessionId, EntityId
from fireside_store import close_current_session, transaction_scope
from pydantic import BaseModel, Field, TypeAdapter

from fireside_server.broadcaster import OWNER_ONLY, Broadcaster, Topic

if TYPE_CHECKING:
    from fireside_server.container import Container
    from fireside_server.tasks import TaskHandle

logger = logging.getLogger(__name__)

ReplyStatus = Literal["running", "succeeded", "failed", "cancelled"]
#: Clients reuse the same reply ID when retrying an authoring message.
REPLY_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class SearchIn(BaseModel):
    web_search: bool = False
    search_query: str = Field(default="", max_length=300)


class AuthoringMessageIn(SearchIn):
    content: str = Field(min_length=1, max_length=20000)
    mode: AuthoringMode = "edit"
    entity_id: EntityId | None = None
    selected_text: str = Field(default="", max_length=2000)


class ReplyError(BaseModel):
    code: ErrorCode
    detail: str


class ReplyState(BaseModel):
    """Snapshot of a reply in progress or its terminal outcome."""

    reply_id: str
    status: ReplyStatus
    content: str = Field(description="User message saved with a successful reply")
    status_message: str = ""
    answer: str = Field(default="", description="Accumulated reply text")
    error: ReplyError | None = None
    result: MessageResult | None = Field(default=None, description="Completed conversation turn")
    started_at: datetime
    ended_at: datetime | None = None


class _PartialAnswer(BaseModel):
    answer: str = ""


@dataclass(eq=False, kw_only=True)
class _Reply:
    reply_id: str
    session_id: AuthoringSessionId
    content: str
    started_at: datetime
    status: ReplyStatus = "running"
    status_message: str = ""
    answer: str = ""
    error: ReplyError | None = None
    result: MessageResult | None = None
    ended_at: datetime | None = None
    handle: TaskHandle | None = None

    def state(self) -> ReplyState:
        return ReplyState(
            reply_id=self.reply_id,
            status=self.status,
            content=self.content,
            status_message=self.status_message,
            answer=self.answer,
            error=self.error,
            result=self.result,
            started_at=self.started_at,
            ended_at=self.ended_at,
        )


#: Frame name, payload and whether to retain it for resumption.
Emit = Callable[[str, dict[str, Any], bool], None]

_STATUS_CODES: dict[str, str] = {
    "Reading workspace": "reading_workspace",
    "Searching sources": "searching_sources",
    "Finding documents": "finding_documents",
    "Reading document": "reading_document",
    "Reading proposal": "reading_proposal",
    "Editing document": "editing_document",
    "Creating document": "creating_document",
    "Updating document": "updating_document",
    "Organizing directory": "organizing_directory",
    "Updating workspace": "updating_workspace",
    "Reviewing changes": "reviewing_changes",
    "Discarding changes": "discarding_changes",
    "Generating reply": "generating_reply",
    "Saving reply": "saving_reply",
}


class ReplyStream:
    """Accumulate the reply and publish updates to its subscribers."""

    def __init__(self, emit: Emit) -> None:
        self.emit = emit
        self.answer = ""
        self.status_message = ""

    def output(self, text: str) -> None:
        partial = parse_partial(text, _PartialAnswer)
        if partial is None:
            return
        if partial.answer and partial.answer != self.answer:
            self.answer = partial.answer
            self.emit("reply.answer", {"content": partial.answer}, False)

    def status(self, message: str, *, code: str | None = None, args: dict[str, str] | None = None) -> None:
        self.status_message = message
        resolved_code = code or _STATUS_CODES.get(message)
        payload: dict[str, Any] = {"message": message}
        if resolved_code is not None:
            payload["code"] = resolved_code
        if args:
            payload["args"] = dict(args)
        self.emit("reply.status", payload, True)

    def status_detail(self, message: str, code: str, args: dict[str, str]) -> None:
        self.status(message, code=code, args=args)


def _ts() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class ReplyRegistry:
    """Track replies by client key until the reconnect window expires."""

    def __init__(self, broadcaster: Broadcaster, *, keep_s: float) -> None:
        self.broadcaster, self.keep_s = broadcaster, keep_s
        self._replies: dict[str, _Reply] = {}

    def _prune(self) -> None:
        now = datetime.now(UTC)
        for reply_id, reply in list(self._replies.items()):
            if reply.ended_at is not None and (now - reply.ended_at).total_seconds() > self.keep_s:
                del self._replies[reply_id]

    def latest(self, session_id: AuthoringSessionId) -> ReplyState | None:
        """Get the latest observable state of a reply."""
        self._prune()
        found = [r for r in self._replies.values() if r.session_id == session_id]
        return found[-1].state() if found else None

    def start(
        self, c: Container, reply_id: str, session_id: AuthoringSessionId, body: AuthoringMessageIn
    ) -> ReplyState:
        """Start or reattach to the requested reply."""
        self._prune()
        existing = self._replies.get(reply_id)
        if existing is not None:
            if existing.session_id != session_id:
                raise ValidationError("Reply ID belongs to a different session", {"reply_id": reply_id})
            logger.info("authoring reply resent reply=%s status=%s", reply_id, existing.status)
            return existing.state()
        if any(r.session_id == session_id and r.status == "running" for r in self._replies.values()):
            raise PreconditionFailed(
                ErrorCode.E_AUTHORING_CONFLICT, "A reply is already in progress", {"session_id": session_id}
            )
        reply = _Reply(reply_id=reply_id, session_id=session_id, content=body.content, started_at=datetime.now(UTC))
        self._replies[reply_id] = reply
        try:
            reply.handle = c.runner.submit(
                "authoring-reply",
                lambda: self._run(c, reply, body),
                ref_type="authoring_session",
                ref_id=session_id,
            )
        except DomainError:
            del self._replies[reply_id]
            raise
        logger.info("authoring reply started reply=%s session=%s", reply_id, session_id)
        return reply.state()

    def cancel(self, reply_id: str) -> bool:
        """Cancel the running reply."""
        reply = self._replies.get(reply_id)
        if reply is None or reply.status != "running" or reply.handle is None or reply.handle.task is None:
            return False
        reply.handle.task.cancel()
        # Cancellation may arrive before _run starts, so the task callback must publish a terminal state.
        reply.handle.task.add_done_callback(lambda _task: self._stopped_if_running(reply))
        logger.info("authoring reply cancel requested reply=%s", reply_id)
        return True

    def _stopped_if_running(self, reply: _Reply) -> None:
        if reply.status == "running":
            self._finish(reply, "cancelled", error=ReplyError(code=ErrorCode.E_CANCELLED, detail="Generation stopped"))

    def owns(self, reply_id: str) -> AuthoringSessionId | None:
        reply = self._replies.get(reply_id)
        return reply.session_id if reply else None

    def _emit(self, reply: _Reply, name: str, payload: dict[str, Any] | None, *, durable: bool = True) -> None:
        topic: Topic = ("authoring", reply.session_id)
        data = {"ts": _ts(), "session_id": reply.session_id, "reply_id": reply.reply_id, "payload": payload}
        self.broadcaster.emit(topic, name, data, OWNER_ONLY, durable=durable)

    def _finish(
        self,
        reply: _Reply,
        status: ReplyStatus,
        *,
        result: MessageResult | None = None,
        error: ReplyError | None = None,
    ) -> None:
        reply.status, reply.result, reply.error, reply.ended_at = status, result, error, datetime.now(UTC)
        if result is not None:
            self._emit(reply, "reply.complete", TypeAdapter(MessageResult).dump_python(result, mode="json"))
        elif error is not None:
            self._emit(reply, "reply.error", error.model_dump(mode="json"))
        logger.info("authoring reply finished reply=%s status=%s", reply.reply_id, status)

    async def _run(self, c: Container, reply: _Reply, body: AuthoringMessageIn) -> None:
        from fireside_authoring.application import AuthoringService

        def emit(name: str, payload: dict[str, Any], durable: bool) -> None:
            if name == "reply.answer":
                reply.answer = payload["content"]
            elif name == "reply.status":
                reply.status_message = payload["message"]
            self._emit(reply, name, payload, durable=durable)

        stream = ReplyStream(emit)
        try:
            svc = await c.load(AuthoringService)
            prepared = await svc.prepare_reply(
                reply.session_id,
                content=body.content,
                mode=body.mode,
                entity_id=body.entity_id,
                selected_text=body.selected_text,
                web_search=body.web_search,
                search_query=body.search_query,
                on_output=stream.output,
                on_status=stream.status,
                on_status_detail=stream.status_detail,
            )
            stream.status("Saving reply")
            async with transaction_scope():
                result = await svc.save_reply(prepared)
            self._finish(reply, "succeeded", result=result)
        except DomainError as exc:
            self._finish(reply, "failed", error=ReplyError(code=exc.code, detail=exc.message))
        except TimeoutError:
            self._finish(
                reply,
                "failed",
                error=ReplyError(code=ErrorCode.E_PROVIDER_UNAVAILABLE, detail="Reply timed out. Retry the request."),
            )
        except asyncio.CancelledError:
            self._finish(reply, "cancelled", error=ReplyError(code=ErrorCode.E_CANCELLED, detail="Generation stopped"))
            raise
        except Exception:  # noqa: BLE001 - Report failure through a frame without exposing internal errors.
            logger.exception("authoring reply failed reply=%s session=%s", reply.reply_id, reply.session_id)
            self._finish(
                reply, "failed", error=ReplyError(code=ErrorCode.E_INTERNAL, detail="Reply failed. Retry the request.")
            )
        finally:
            await close_current_session()


__all__ = [
    "REPLY_ID_PATTERN",
    "AuthoringMessageIn",
    "ReplyError",
    "ReplyRegistry",
    "ReplyState",
    "ReplyStatus",
    "ReplyStream",
    "SearchIn",
]
