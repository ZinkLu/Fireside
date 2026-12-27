"""Post-commit compaction of one native conversation window."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from functools import partial

from fireside_kernel.errors import DomainError, ErrorCode
from pydantic import BaseModel
from pydantic_ai.messages import CompactionPart, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart
from pydantic_ai_harness.compaction import SummarizingCompaction, compact_now, estimate_context_tokens

from fireside_agents.compaction import SessionSnapshot, WindowStore
from fireside_agents.loop import Conversation, LoopRequest
from fireside_llm._pai import Metering
from fireside_llm.gateway import Gateway
from fireside_llm.models.tokens import estimate_tokens
from fireside_models.agents import AgentRole, AgentTrace, ConversationWindow, HarnessSettings, TraceOutcome
from fireside_models.ids import new_agent_trace_id
from fireside_models.llm import CallContext, Purpose

logger = logging.getLogger(__name__)

SUMMARY_PROMPT = """Summarize the conversation so far for the agent that continues it.

{focus}

<messages>
{messages}
</messages>"""

DEFAULT_SUMMARY_FOCUS = (
    "Retain concrete decisions, unresolved actions, constraints and exact names, in the language of the conversation."
)


@dataclass(frozen=True)
class CompactionSettings:
    """The committed run's model attribution and limits, independent of its tools and prompt."""

    role: AgentRole
    name: str
    ctx: CallContext
    harness: HarnessSettings
    context_window: int
    refresh_key: str | None = None


def _field(part: UserPromptPart, key: str) -> dict[str, object] | None:
    if not isinstance(part.content, str) or key not in part.content:
        return None
    try:
        data = json.loads(part.content)
    except ValueError:
        return None
    return data if isinstance(data, dict) and key in data else None


def resume_prompt[OutT: BaseModel | str](history: list[ModelMessage], request: LoopRequest[OutT]) -> LoopRequest[OutT]:
    """Restore a field only when the loaded summary has no subsequent delivery.

    Inspect the actual window used for inference. This also handles a splice during a turn,
    a discarded fork, a failed publication and a room that reopened after a splice.
    """
    if not request.refresh_on_compaction:
        return request
    key, value = request.refresh_on_compaction
    for message in reversed(history):
        if not isinstance(message, ModelRequest):
            continue
        for part in message.parts:
            if isinstance(part, UserPromptPart) and _field(part, key) is not None:
                return request
            if isinstance(part, CompactionPart):
                data = json.loads(request.prompt)
                if key in data or not value:
                    return request
                data[key] = value
                return replace(request, prompt=json.dumps(data, ensure_ascii=False))
    return request


class AsyncCompaction:
    """Schedule at most one summary and splice it into the committed history."""

    def __init__(
        self,
        conversation: Conversation,
        store: WindowStore,
        gateway: Gateway,
        record: Callable[[AgentTrace], Awaitable[None]] | None,
    ) -> None:
        self._conversation = conversation
        self._store = store
        self._gateway = gateway
        self._record = record
        self._task: asyncio.Task[None] | None = None
        # A turn that started before a splice reports usage for the old window. A turn that started
        # before cancellation must also leave the conversation quiet when it finishes publishing.
        self.revision = 0

    async def after_turn(self, settings: CompactionSettings, revision: int, saved: ConversationWindow) -> None:
        spawn = self._conversation.spawn
        if spawn is None or self.revision != revision or (self._task is not None and not self._task.done()):
            return
        try:
            history = ModelMessagesTypeAdapter.validate_json(saved.messages_json)
            if estimate_context_tokens(history, estimate_tokens) >= settings.harness.compact_threshold(
                settings.context_window
            ):
                self._task = spawn(partial(self._run, saved.model_id, settings))
        except Exception:  # noqa: BLE001 - housekeeping never fails publication
            logger.warning("Could not schedule compaction for %s", settings.name, exc_info=True)

    def cancel(self) -> None:
        self.revision += 1
        if self._task is not None:
            self._task.cancel()

    async def _summarize(self, window: ConversationWindow, settings: CompactionSettings, meter: Metering) -> str:
        focus = self._conversation.compaction_focus() if self._conversation.compaction_focus else ""
        text = focus if focus.strip() else DEFAULT_SUMMARY_FOCUS
        prompt = SUMMARY_PROMPT.replace("{focus}", text.replace("{", "{{").replace("}", "}}"))
        history = ModelMessagesTypeAdapter.validate_json(window.messages_json)
        # Work only on this detached snapshot. Remove superseded fields before the
        # summarizer reads them, including from the messages the harness will keep.
        if key := settings.refresh_key:
            for message in history:
                if isinstance(message, ModelRequest):
                    for part in message.parts:
                        if isinstance(part, UserPromptPart) and (data := _field(part, key)) is not None:
                            del data[key]
                            part.content = json.dumps(data, ensure_ascii=False)
        compacted = await compact_now(
            SummarizingCompaction(
                keep_messages=settings.harness.compact_keep_messages, summary_prompt=prompt, tokenizer=estimate_tokens
            ),
            history,
            model=meter.model,
            conversation_id=f"{settings.name}.compaction",
        )
        if compacted != history and self._conversation.private_records:
            records = await self._conversation.private_records()
            if records:
                for index, message in enumerate(compacted):
                    if isinstance(message, ModelRequest) and any(isinstance(p, CompactionPart) for p in message.parts):
                        parts = [
                            replace(p, content=f"{p.content}\n\nCurrent private records\n{records}")
                            if isinstance(p, CompactionPart) and p.content
                            else p
                            for p in message.parts
                        ]
                        compacted[index] = replace(message, parts=parts)
                        break
        return ModelMessagesTypeAdapter.dump_json(compacted).decode()

    async def _run(self, model_id: str, settings: CompactionSettings) -> None:
        ctx = settings.ctx
        started = self._gateway.clock.now()
        meter: Metering | None = None
        applied = False
        outcome: TraceOutcome = "ok"
        error = None
        attempted = False
        try:
            # A job can wait for a runner slot while turns continue. Load its snapshot when the job starts.
            saved = await self._store.load(self._conversation.key)
            if saved is None or saved.model_id != model_id:
                return
            attempted = True
            snapshot = SessionSnapshot.of(model_id, saved.messages_json)
            # Bill the separate purpose on the model that actually produced this window.
            async with self._gateway.metered(
                Purpose.compact, ctx.model_copy(update={"model_override": model_id, "cancel_check": None})
            ) as m:
                meter = m
                summary = await self._summarize(saved, settings, m)
            del saved
            if snapshot.shrinks(summary):
                applied = await self._store.splice(self._conversation.key, snapshot, summary)
                if applied:
                    self.revision += 1
        except BaseException as exc:
            attempted = True
            if isinstance(exc, DomainError):
                outcome = "cancelled" if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED) else "failed"
                error = f"{exc.code.value}: {exc.message}"
            else:
                outcome = "failed" if isinstance(exc, Exception) else "cancelled"
                error = f"{type(exc).__name__}: {exc}"
            if not isinstance(exc, Exception):
                raise
            logger.warning("Background compaction failed for %s", settings.name, exc_info=True)
        finally:
            if attempted and self._record is not None:
                usage = meter.usage if meter else None
                await self._record(
                    AgentTrace(
                        id=new_agent_trace_id(),
                        role=settings.role,
                        purpose=Purpose.compact.value,
                        outcome=outcome,
                        started_at=started,
                        ended_at=self._gateway.clock.now(),
                        game_id=ctx.game_id,
                        seat_id=ctx.seat_id,
                        output={"compaction": applied},
                        requests=meter.requests if meter else 0,
                        tokens_in=usage.tokens_in if usage else 0,
                        tokens_out=usage.tokens_out if usage else 0,
                        tokens_cache_read=usage.tokens_cache_read if usage else 0,
                        cost_usd_micros=usage.cost_usd_micros if usage else 0,
                        cost_unknown=usage.cost_unknown if usage else False,
                        error=error,
                        loop="pydantic_ai",
                        requested_model=ctx.model_override,
                        model=(usage.model or None) if usage else None,
                    )
                )
