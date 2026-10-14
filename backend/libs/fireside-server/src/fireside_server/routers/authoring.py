"""作者专用的 Base Wiki 创作助手（21-authoring.md）。

联网检索与模型调用都在用例里、事务外完成；路由只决定事务边界：生成 / 回复先算好，再在短写事务里落库。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import anyio
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from fireside_agents.model import LoopName
from fireside_authoring.domain.model import (
    AuthoringMode,
    AuthoringSession,
    MessageResult,
    Operation,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
    SessionDetail,
)
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import AuthoringProposalId, AuthoringSessionId, EntityId, WorldId
from fireside_store import close_current_session
from fireside_world.domain.model import EntityKind
from pydantic import BaseModel, Field, TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from fireside_server.container import Container
from fireside_server.deps import author_view, authoring_service, get_container, write

if TYPE_CHECKING:
    from fireside_authoring.application import AuthoringService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["authoring"], dependencies=[Depends(author_view)])


class SessionIn(BaseModel):
    title: str = Field(default="", max_length=120)
    loop: LoopName | None = None


class SearchIn(BaseModel):
    web_search: bool = False
    search_query: str = Field(default="", max_length=300)


class GenerateIn(SearchIn):
    prompt: str = Field(default="", max_length=20000)
    kind: EntityKind | None = None
    entity_id: EntityId | None = None
    context_entity_id: EntityId | None = None
    selected_text: str = Field(default="", max_length=2000)


class MessageIn(SearchIn):
    content: str = Field(min_length=1, max_length=20000)
    mode: AuthoringMode = "edit"
    entity_id: EntityId | None = None
    context_entity_id: EntityId | None = None
    selected_text: str = Field(default="", max_length=2000)


class ApplyIn(BaseModel):
    expected_revision: int | None = Field(default=None, ge=0)
    operation_indexes: tuple[int, ...] | None = None


class ProposalPatch(BaseModel):
    expected_revision: int = Field(ge=0)
    operations: tuple[Operation, ...] = Field(min_length=1, max_length=30)


class Capabilities(BaseModel):
    web_search: SearchCapabilities


class _PartialAnswer(BaseModel):
    answer: str = ""


class _AnswerEvent(BaseModel):
    content: str


class _StatusEvent(BaseModel):
    message: str


class _ErrorEvent(BaseModel):
    code: ErrorCode
    detail: str


def _sse(event: str, data: BaseModel | MessageResult) -> str:
    return f"event: {event}\ndata: {TypeAdapter(type(data)).dump_json(data).decode()}\n\n"


class _ReplyStream:
    """原生模型增量只投影 answer 字段；提案必须完整验证并落库才交给浏览器。"""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.answer = ""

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
            self.queue.put_nowait(_sse("answer", _AnswerEvent(content=partial.answer)))

    def status(self, message: str) -> None:
        self.queue.put_nowait(_sse("status", _StatusEvent(message=message)))


@router.get("/authoring/capabilities", operation_id="authoring_capabilities")
async def capabilities(svc: AuthoringService = Depends(authoring_service)) -> Capabilities:
    return Capabilities(web_search=svc.capabilities())


@router.get("/worlds/{world_id}/authoring/sessions", operation_id="authoring_sessions_list")
async def sessions(
    world_id: WorldId, svc: AuthoringService = Depends(authoring_service)
) -> tuple[AuthoringSession, ...]:
    return await svc.list_sessions(world_id)


@router.post("/worlds/{world_id}/authoring/sessions", status_code=201, operation_id="authoring_sessions_create")
async def create_session(
    world_id: WorldId,
    body: SessionIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> AuthoringSession:
    async with write(c):
        return await svc.create_session(world_id, title=body.title, loop=body.loop)


@router.get("/authoring/sessions/{session_id}", operation_id="authoring_sessions_get")
async def session_detail(
    session_id: AuthoringSessionId, svc: AuthoringService = Depends(authoring_service)
) -> SessionDetail:
    return await svc.session_detail(session_id)


@router.post("/authoring/sessions/{session_id}/messages", operation_id="authoring_messages_create")
async def send_message(
    session_id: AuthoringSessionId,
    body: MessageIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> MessageResult:
    prepared = await svc.prepare_reply(
        session_id,
        content=body.content,
        mode=body.mode,
        entity_id=body.entity_id,
        context_entity_id=body.context_entity_id,
        selected_text=body.selected_text,
        web_search=body.web_search,
        search_query=body.search_query,
    )
    async with write(c):
        return await svc.save_reply(prepared)


@router.post(
    "/authoring/sessions/{session_id}/messages/stream",
    operation_id="authoring_messages_stream",
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_message(
    session_id: AuthoringSessionId,
    body: MessageIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> StreamingResponse:
    """单次发送的 SSE：status、answer（累计正文）、complete（MessageResult）、error。断开即取消。"""
    await svc.get_session(session_id)
    await close_current_session()
    stream = _ReplyStream()

    async def produce() -> None:
        try:
            prepared = await svc.prepare_reply(
                session_id,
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
            async with write(c):
                result = await svc.save_reply(prepared)
            stream.queue.put_nowait(_sse("complete", result))
        except DomainError as exc:
            stream.queue.put_nowait(_sse("error", _ErrorEvent(code=exc.code, detail=exc.message)))
        except TimeoutError:
            stream.queue.put_nowait(
                _sse("error", _ErrorEvent(code=ErrorCode.E_PROVIDER_UNAVAILABLE, detail="回复超时，请重试"))
            )
        except Exception:  # noqa: BLE001 - HTTP 头已发送，只能在流中报告失败，不泄漏内部异常。
            logger.exception("authoring stream failed session=%s", session_id)
            stream.queue.put_nowait(
                _sse("error", _ErrorEvent(code=ErrorCode.E_INTERNAL, detail="回复生成失败，请重试"))
            )
        finally:
            await close_current_session()
            stream.queue.put_nowait(None)

    async def events() -> AsyncIterator[str]:
        task = asyncio.create_task(produce())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(stream.queue.get(), timeout=15)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if event is None:
                    break
                yield event
        finally:
            # Starlette 的断连会取消整个任务组；屏蔽重复取消，等 producer 完成账本与会话清理。
            with anyio.CancelScope(shield=True):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/worlds/{world_id}/authoring/generate", status_code=201, operation_id="authoring_generate")
async def generate(
    world_id: WorldId,
    body: GenerateIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    prepared = await svc.generate(
        world_id,
        prompt=body.prompt,
        kind=body.kind,
        entity_id=body.entity_id,
        context_entity_id=body.context_entity_id,
        selected_text=body.selected_text,
        web_search=body.web_search,
        search_query=body.search_query,
    )
    async with write(c):
        return await svc.save_proposal(prepared)


@router.patch("/authoring/proposals/{proposal_id}", operation_id="authoring_proposals_update")
async def update_proposal(
    proposal_id: AuthoringProposalId,
    body: ProposalPatch,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    async with write(c):
        return await svc.update_proposal(
            proposal_id, operations=body.operations, expected_revision=body.expected_revision
        )


@router.post("/authoring/proposals/{proposal_id}/apply", operation_id="authoring_proposals_apply")
async def apply_proposal(
    proposal_id: AuthoringProposalId,
    body: ApplyIn | None = None,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    async with write(c):
        return await svc.apply(
            proposal_id,
            operation_indexes=body.operation_indexes if body else None,
            expected_revision=body.expected_revision if body else None,
        )


@router.post("/authoring/proposals/{proposal_id}/reject", operation_id="authoring_proposals_reject")
async def reject_proposal(
    proposal_id: AuthoringProposalId,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    async with write(c):
        return await svc.reject(proposal_id)


@router.get("/worlds/{world_id}/authoring/proposals", operation_id="authoring_proposals_list")
async def list_proposals(
    world_id: WorldId,
    status: ProposalStatus | None = None,
    svc: AuthoringService = Depends(authoring_service),
) -> tuple[Proposal, ...]:
    return await svc.list_proposals(world_id, status=status)


@router.get("/authoring/proposals/{proposal_id}", operation_id="authoring_proposals_get")
async def get_proposal(
    proposal_id: AuthoringProposalId, svc: AuthoringService = Depends(authoring_service)
) -> Proposal:
    return await svc.get_proposal(proposal_id)
