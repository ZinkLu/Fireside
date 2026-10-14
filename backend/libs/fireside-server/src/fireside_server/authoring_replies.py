"""创作助手回复：后台任务与断线恢复（21-authoring.md，30-contracts/02-realtime.md §创作助手回复）。

回复由浏览器经实时连接发起（``authoring.send``），但在服务端后台任务里跑：连接断开不会打断它，只有显式
``authoring.cancel`` 或进程退出才会停。

- 进度帧发到 ``("authoring", session_id)`` 话题：``reply.status`` / ``reply.complete`` / ``reply.error`` 进续传缓冲；
  ``reply.answer``（累计正文，变化很频繁）只推给在线订阅者，断线后由订阅时的 ``reply.snapshot`` 补齐；
- 最近的回复状态留在内存，保留 ``server.realtime.ring_ttl_s``，供重读（``GET /authoring/sessions/{id}`` 的
  ``latest_reply``）与订阅快照使用；
- 同一个 ``reply_id`` 再发只回确认，不会再生成一次；同一段对话同时只跑一条回复。

进程重启后内存状态丢失：客户端重读时既没有在跑的回复、也没有已存的消息，即判定为中断。
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from fireside_authoring.domain.model import AuthoringMode, MessageResult
from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.ids import AuthoringSessionId, EntityId
from fireside_store import close_current_session, transaction_scope
from pydantic import BaseModel, Field, TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from fireside_server.broadcaster import AUTHOR_ONLY, Broadcaster, Topic

if TYPE_CHECKING:
    from fireside_server.container import Container
    from fireside_server.tasks import TaskHandle

logger = logging.getLogger(__name__)

ReplyStatus = Literal["running", "succeeded", "failed", "cancelled"]
#: 回复 id 由客户端生成（重发同一条时不变），服务端据此去重。
REPLY_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class SearchIn(BaseModel):
    web_search: bool = False
    search_query: str = Field(default="", max_length=300)


class AuthoringMessageIn(SearchIn):
    content: str = Field(min_length=1, max_length=20000)
    mode: AuthoringMode = "edit"
    entity_id: EntityId | None = None
    context_entity_id: EntityId | None = None
    selected_text: str = Field(default="", max_length=2000)


class ReplyError(BaseModel):
    code: ErrorCode
    detail: str


class ReplyState(BaseModel):
    """一条后台回复此刻的状态。只在内存里，保留约十分钟；进程重启后没有。"""

    reply_id: str
    status: ReplyStatus
    content: str = Field(description="这次发出的内容；成功后才与回复一起写入对话")
    status_message: str = ""
    answer: str = Field(default="", description="已生成的正文（累计快照）")
    error: ReplyError | None = None
    result: MessageResult | None = Field(default=None, description="成功时写入的这一轮对话")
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


#: (帧名, payload, 是否进续传缓冲)
Emit = Callable[[str, dict[str, Any], bool], None]


class ReplyStream:
    """原生模型增量只投影 answer 字段；提案必须完整验证并落库才交给浏览器。"""

    def __init__(self, emit: Emit) -> None:
        self.emit = emit
        self.answer = ""
        self.status_message = ""

    def output(self, text: str) -> None:
        if text.lstrip().startswith("```"):
            text = text[text.find("{") :]
        # 部分提供方用 \\uXXXX 返回中文；一帧可能停在转义中间，只暂缓那个未完整的字符。
        match = re.search(r"(?<!\\)(?:\\\\)*\\(?:u[0-9a-fA-F]{0,3})?$", text)
        if match is not None:
            text = text[: text.rfind("\\")]
        try:
            partial = TypeAdapter(_PartialAnswer).validate_json(text, experimental_allow_partial="trailing-strings")
        except PydanticValidationError:
            return
        if partial.answer and partial.answer != self.answer:
            self.answer = partial.answer
            self.emit("reply.answer", {"content": partial.answer}, False)

    def status(self, message: str) -> None:
        self.status_message = message
        self.emit("reply.status", {"message": message}, True)


def _ts() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class ReplyRegistry:
    """进程内的回复登记表；所有方法都在事件循环线程上调用。"""

    def __init__(self, broadcaster: Broadcaster, *, keep_s: float) -> None:
        self.broadcaster, self.keep_s = broadcaster, keep_s
        self._replies: dict[str, _Reply] = {}

    def _prune(self) -> None:
        now = datetime.now(UTC)
        for reply_id, reply in list(self._replies.items()):
            if reply.ended_at is not None and (now - reply.ended_at).total_seconds() > self.keep_s:
                del self._replies[reply_id]

    def latest(self, session_id: AuthoringSessionId) -> ReplyState | None:
        """这段对话最近一次后台回复（登记顺序最后的那条）。"""
        self._prune()
        found = [r for r in self._replies.values() if r.session_id == session_id]
        return found[-1].state() if found else None

    def start(
        self, c: Container, reply_id: str, session_id: AuthoringSessionId, body: AuthoringMessageIn
    ) -> ReplyState:
        """登记并在后台开始生成；同一个 ``reply_id`` 已登记过就原样返回（不再生成）。"""
        self._prune()
        existing = self._replies.get(reply_id)
        if existing is not None:
            if existing.session_id != session_id:
                raise ValidationError("这个回复编号已用于另一段对话", {"reply_id": reply_id})
            logger.info("authoring reply resent reply=%s status=%s", reply_id, existing.status)
            return existing.state()
        if any(r.session_id == session_id and r.status == "running" for r in self._replies.values()):
            raise PreconditionFailed(
                ErrorCode.E_AUTHORING_CONFLICT, "上一条回复还在生成，请稍候", {"session_id": session_id}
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
        """显式停止；断开连接从不调用它。已结束的回复返回 False。"""
        reply = self._replies.get(reply_id)
        if reply is None or reply.status != "running" or reply.handle is None or reply.handle.task is None:
            return False
        reply.handle.task.cancel()
        logger.info("authoring reply cancel requested reply=%s", reply_id)
        return True

    def owns(self, reply_id: str) -> AuthoringSessionId | None:
        reply = self._replies.get(reply_id)
        return reply.session_id if reply else None

    # -------------------------------------------------------------- 执行
    def _emit(self, reply: _Reply, name: str, payload: dict[str, Any] | None, *, durable: bool = True) -> None:
        topic: Topic = ("authoring", reply.session_id)
        data = {"ts": _ts(), "session_id": reply.session_id, "reply_id": reply.reply_id, "payload": payload}
        self.broadcaster.emit(topic, name, data, AUTHOR_ONLY, durable=durable)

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
                context_entity_id=body.context_entity_id,
                selected_text=body.selected_text,
                web_search=body.web_search,
                search_query=body.search_query,
                on_output=stream.output,
                on_status=stream.status,
            )
            stream.status("正在保存回复…")
            async with transaction_scope():
                result = await svc.save_reply(prepared)
            self._finish(reply, "succeeded", result=result)
        except DomainError as exc:
            self._finish(reply, "failed", error=ReplyError(code=exc.code, detail=exc.message))
        except TimeoutError:
            self._finish(
                reply, "failed", error=ReplyError(code=ErrorCode.E_PROVIDER_UNAVAILABLE, detail="回复超时，请重试")
            )
        except asyncio.CancelledError:
            self._finish(reply, "cancelled", error=ReplyError(code=ErrorCode.E_CANCELLED, detail="已停止生成"))
            raise
        except Exception:  # noqa: BLE001 - 后台任务只能用帧报告失败，不泄漏内部异常。
            logger.exception("authoring reply failed reply=%s session=%s", reply.reply_id, reply.session_id)
            self._finish(reply, "failed", error=ReplyError(code=ErrorCode.E_INTERNAL, detail="回复生成失败，请重试"))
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
