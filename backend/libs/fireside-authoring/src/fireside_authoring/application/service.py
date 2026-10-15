"""创作助手的用例（21-authoring.md）：先读取、检索与生成（不持写锁），再由组合层开短事务审阅写入。

模型与系统提示词按设置页「角色模板 · 创作助手」配置（D-057）：模板没选模型时落到缺省模型槽位。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, get_args

from fireside_agents.host import AgentHost
from fireside_agents.loop import AgentLoop, LoopCapture, LoopRequest
from fireside_agents.model import AgentTemplate, LoopName, default_profile
from fireside_agents.tools import TurnDeps
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import (
    AuthoringProposalId,
    AuthoringSessionId,
    ChannelId,
    EntityId,
    FactId,
    WorldId,
    new_authoring_message_id,
    new_authoring_proposal_id,
    new_authoring_session_id,
)
from fireside_kernel.triple import Triple
from fireside_llm import CallContext, Message
from fireside_world.domain.model import Entity, EntityKind, Fact, Knowledge, ProfilePatch
from fireside_world.domain.ports import EntityRepository, FactRepository, TerminationRepository
from fireside_world.domain.predicates import PredicateRegistry
from pydantic import TypeAdapter

from fireside_authoring.application.prompts import (
    ENTRY_PROMPT,
    FRAMEWORK_PROMPT,
    system_prompt,
)
from fireside_authoring.application.tools import AuthoringTools
from fireside_authoring.config import AuthoringConfig
from fireside_authoring.domain.model import (
    AuthoringMessage,
    AuthoringMode,
    AuthoringOutput,
    AuthoringSession,
    BeforeState,
    Citation,
    GenerationRequest,
    KnowledgeDraft,
    MessageResult,
    Operation,
    PreparedReply,
    ProfileDraft,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
    SessionDetail,
    WorldSnapshot,
)
from fireside_authoring.domain.ports import (
    AuthoringMessageRepository,
    AuthoringProposalRepository,
    AuthoringSessionRepository,
    WebSearch,
)

if TYPE_CHECKING:
    from fireside_agents.application import AgentTemplateService
    from fireside_world.application import EntityService, FactService, WorldService

    from fireside_authoring.application.reading import AuthoringReadService

logger = logging.getLogger(__name__)

#: 设置页「角色模板」里创作助手的角色名。
TEMPLATE_ROLE = "authoring_assistant"


def _profile(value: ProfileDraft | None) -> ProfilePatch | None:
    return None if value is None else ProfilePatch(**value.model_dump())


def _conflict(message: str) -> PreconditionFailed:
    return PreconditionFailed(ErrorCode.E_AUTHORING_CONFLICT, message)


class AuthoringService(BaseService):
    """会话、提案与采纳。模型调用和联网检索都在事务外；写入方法由调用方包在短写事务里。"""

    authoring_sessions: AuthoringSessionRepository
    authoring_messages: AuthoringMessageRepository
    authoring_proposals: AuthoringProposalRepository
    entities: EntityRepository
    facts: FactRepository
    terminations: TerminationRepository
    clock: Clock
    agent_host: AgentHost
    config: AuthoringConfig
    registry: PredicateRegistry
    web_search: WebSearch
    entity_service: EntityService
    fact_service: FactService
    world_service: WorldService
    agent_template_service: AgentTemplateService
    authoring_reader: AuthoringReadService

    def capabilities(self) -> SearchCapabilities:
        return self.web_search.capabilities()

    async def snapshot(self, world_id: WorldId) -> WorldSnapshot:
        world = await self.world_service.get_world(world_id)
        entities = tuple(sorted(await self.entities.list(world_id, include_archived=True), key=lambda x: x.id))
        facts = tuple(sorted(await self.facts.by_world(world_id, layer="world"), key=lambda x: x.id))
        terms = tuple(sorted(await self.terminations.for_facts(f.id for f in facts), key=lambda x: x.id))
        payload = json.dumps(
            (asdict(world), [asdict(e) for e in entities], [asdict(f) for f in facts], [asdict(t) for t in terms]),
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        terminated = {t.fact_id for t in terms if t.act_id is None}
        return WorldSnapshot(
            world=world,
            entities=entities,
            facts=tuple(f for f in facts if f.id not in terminated),
            revision=hashlib.sha256(payload.encode()).hexdigest(),
        )

    # -------------------------------------------------------------- 会话
    async def create_session(
        self, world_id: WorldId, *, title: str = "", loop: LoopName | None = None
    ) -> AuthoringSession:
        await self.world_service.get_world(world_id)
        template = await self.agent_template_service.get_template(TEMPLATE_ROLE)
        default_loop = template.loop or self.agent_host.config.loop
        selected_loop = loop or default_loop
        # 构造时只验证安装情况，不发起模型调用；失败不会创建半成品会话。
        self.agent_host.loop_for(template.model_copy(update={"loop": selected_loop}))
        now = self.clock.now()
        session = AuthoringSession(
            id=new_authoring_session_id(),
            world_id=world_id,
            title=title.strip()[:120] or "创作对话",
            created_at=now,
            updated_at=now,
            loop=selected_loop,
            model=template.model if selected_loop == default_loop else None,
        )
        await self.authoring_sessions.add(session)
        logger.info("authoring session created world=%s session=%s", world_id, session.id)
        return session

    async def list_sessions(self, world_id: WorldId) -> tuple[AuthoringSession, ...]:
        await self.world_service.get_world(world_id)
        return tuple([await self._known_engine(s) for s in await self.authoring_sessions.by_world(world_id)])

    async def get_session(self, session_id: AuthoringSessionId) -> AuthoringSession:
        session = await self.authoring_sessions.get(session_id)
        if session is None:
            raise NotFound("创作对话", session_id)
        await self.world_service.get_world(session.world_id)
        return await self._known_engine(session)

    async def _known_engine(self, session: AuthoringSession) -> AuthoringSession:
        """存量会话的引擎已移除（如 antigravity，D-069）：改用新会话此刻的缺省引擎与型号并记 warning。

        与角色模板的宽容读取同理（22-tool-layer §4.2）：会话照常可读、可续聊；库里的旧值不改写，
        这类会话一直跟随创作助手的缺省引擎（与模板里 ``loop = None`` 的含义相同）。
        """
        if session.loop in get_args(LoopName):
            return session
        template = await self.agent_template_service.get_template(TEMPLATE_ROLE)
        loop = template.loop or self.agent_host.config.loop
        logger.warning(
            "authoring session %s uses removed engine %r; following the default engine %s",
            session.id,
            session.loop,
            loop,
        )
        return replace(session, loop=loop, model=template.model)

    async def session_detail(self, session_id: AuthoringSessionId) -> SessionDetail:
        return SessionDetail(
            session=await self.get_session(session_id),
            messages=await self.authoring_messages.by_session(session_id),
            proposals=await self.authoring_proposals.by_session(session_id),
        )

    # -------------------------------------------------------------- 生成
    def _wiki_sources(self, snapshot: WorldSnapshot) -> tuple[Citation, ...]:
        names: dict[str, str] = {e.id: e.name for e in snapshot.entities}
        return (
            Citation(kind="world", id=snapshot.world.id, label=snapshot.world.name, excerpt=snapshot.world.description),
            *(
                Citation(kind="entity", id=e.id, label=e.name, excerpt=_entity_excerpt(e))
                for e in snapshot.entities
                if e.status == "active"
            ),
            *(
                Citation(kind="fact", id=f.id, label=f.statement[:80], excerpt=_fact_excerpt(f, names, self.registry))
                for f in snapshot.facts
            ),
        )

    def _context(
        self,
        snapshot: WorldSnapshot,
        query: str,
        entity_id: EntityId | None,
        sources: tuple[Citation, ...],
        budget: int,
    ) -> tuple[Citation, ...]:
        tokens = set(re.findall(r"[\w]+", query.lower()))
        tokens.update(query[i : i + 2] for i in range(max(0, len(query) - 1)) if query[i : i + 2].strip())
        candidates = [
            Citation(kind="entity", id=e.id, label=e.name, excerpt=_entity_excerpt(e))
            for e in snapshot.entities
            if e.status == "active"
        ]
        candidates += [
            Citation(
                kind="fact",
                id=f.id,
                label=f.statement[:80],
                excerpt=_fact_excerpt(f, {e.id: e.name for e in snapshot.entities}, self.registry),
            )
            for f in snapshot.facts
        ]
        candidates.sort(
            key=lambda c: (c.id == entity_id, sum(t in (c.label + c.excerpt).lower() for t in tokens)), reverse=True
        )
        result = [
            Citation(
                kind="world",
                id=snapshot.world.id,
                label=snapshot.world.name,
                excerpt=snapshot.world.description[: min(12000, budget // 4)],
            )
        ]
        # 资料只来自服务端快照与可信的检索适配器，从不取自模型输出。
        ordered = [
            *(c for c in candidates if c.id == entity_id),
            *sources,
            *(c for c in candidates if c.id != entity_id),
        ]
        remaining = budget - len(result[0].model_dump_json())
        for citation in ordered:
            if remaining <= 0:
                break
            overhead = len(citation.model_copy(update={"excerpt": ""}).model_dump_json()) + 40
            if remaining <= overhead:
                continue
            clipped = citation.model_copy(update={"excerpt": citation.excerpt[: min(remaining - overhead, 12000)]})
            result.append(clipped)
            remaining -= len(clipped.model_dump_json()) + 40
        return tuple(result)

    async def _sources(self, *, web_search: bool, search_query: str) -> tuple[Citation, ...]:
        """作者打开联网检索时才查；只发送单独填写的检索词，不发送正文或 Wiki。"""
        if not web_search:
            return ()
        if not search_query.strip():
            raise ValidationError("联网检索需要明确填写检索关键词")
        return await self.web_search.search(search_query)

    async def _generate(
        self,
        snapshot: WorldSnapshot,
        *,
        prompt: str,
        mode: AuthoringMode,
        entity_id: EntityId | None,
        context_entity_id: EntityId | None,
        kind: EntityKind | None,
        selected_text: str,
        sources: tuple[Citation, ...],
        history: tuple[AuthoringMessage, ...] = (),
        proposals: tuple[Proposal, ...] = (),
        session: AuthoringSession | None = None,
        on_output: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> tuple[AuthoringOutput, tuple[Citation, ...]]:
        template = await self.agent_template_service.get_template(TEMPLATE_ROLE)
        if session is not None:
            template = template.model_copy(update={"loop": session.loop, "model": session.model})
        loop = self.agent_host.loop_for(template)
        system = system_prompt(template.system_prompt, loop.tool_names)
        budget = self.config.max_context_chars - len(system) - len(prompt) - len(selected_text) - 2000
        if budget < 1000:
            raise ValidationError("创作要求超过当前上下文容量，请缩短内容")
        history_messages: list[Message] = []
        history_budget = budget // 4
        for item in reversed(history[-self.config.max_history_messages :]):
            content = item.content[:8000]
            if len(content) > history_budget:
                break
            history_messages.insert(0, Message(role=item.role, content=content))
            history_budget -= len(content)
        state = TypeAdapter(tuple[Proposal, ...]).dump_json(proposals[-5:]).decode() if proposals else ""
        state = state[: budget // 4]
        source_budget = budget - len(state) - sum(len(m.content) for m in history_messages)
        citations = self._context(
            snapshot, prompt + selected_text, entity_id or context_entity_id, sources, source_budget
        )
        request = GenerationRequest(
            world_id=snapshot.world.id,
            world_name=snapshot.world.name,
            mode=mode,
            prompt=prompt,
            entity_id=entity_id,
            context_entity_id=context_entity_id,
            kind=kind,
            selected_text=selected_text,
            sources=citations,
            predicates=tuple(
                name
                for name in self.registry.names()
                if (spec := self.registry.get(name)) and spec.object_kind != "literal"
            ),
            history=tuple(history_messages),
            proposal_history=state,
        )
        logger.info(
            "authoring generate world=%s mode=%s sources=%d model=%s",
            snapshot.world.id,
            mode,
            len(citations),
            template.model or "default",
        )
        tools = AuthoringTools(
            world_id=snapshot.world.id,
            sources=self._wiki_sources(snapshot),
            reader=self.authoring_reader,
        )
        if on_status is not None:
            on_status("正在生成回复…")
        result = await self._run(loop, template, request, system, tools, on_output=on_output, on_status=on_status)
        if mode == "ask":
            result = result.model_copy(update={"operations": ()})
        # 引用只能来自服务端预置或工具真正读到的资料，模型不能伪造来源。
        available = {(c.id, c.excerpt): c for c in (*citations, *tools.seen)}
        allowed = set(result.citation_ids)
        used = tuple(c for c in available.values() if c.id in allowed or c.kind in ("web", "document"))
        if allowed - {c.id for c in available.values()}:
            logger.warning("authoring ignored unknown model citations world=%s", snapshot.world.id)
        return result, used

    async def _run(
        self,
        loop: AgentLoop,
        template: AgentTemplate,
        request: GenerationRequest,
        instructions: str,
        tools: AuthoringTools,
        *,
        on_output: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> AuthoringOutput:
        ctx = CallContext(world_id=request.world_id, model_override=template.model)
        deps = TurnDeps(
            profile=replace(default_profile(ChannelId(""), TEMPLATE_ROLE), max_tool_calls=12),
            ctx=ctx,
            config=self.agent_host.config,
        )
        async with asyncio.timeout(self.config.timeout_s):
            result = await loop.run(
                LoopRequest(
                    purpose="authoring_chat" if request.mode == "ask" else "authoring_generate",
                    name=TEMPLATE_ROLE,
                    prompt=request.model_dump_json(),
                    instructions=instructions,
                    output_type=AuthoringOutput,
                    tools=tools.library(),
                    harness=template.harness,
                    ctx=ctx,
                    deps=deps,
                    max_tool_calls=deps.profile.max_tool_calls,
                    max_tokens=self.config.max_output_tokens,
                    on_output=on_output,
                    on_tool_status=on_status,
                ),
                LoopCapture(),
            )
        return result.output

    async def generate(
        self,
        world_id: WorldId,
        *,
        prompt: str = "",
        kind: EntityKind | None = None,
        entity_id: EntityId | None = None,
        context_entity_id: EntityId | None = None,
        selected_text: str = "",
        web_search: bool = False,
        search_query: str = "",
    ) -> Proposal:
        """起草一份待审阅提案；不落库（调用方在短写事务里 ``save_proposal``）。"""
        snapshot = await self.snapshot(world_id)
        _check_targets(snapshot, entity_id, context_entity_id)
        sources = await self._sources(web_search=web_search, search_query=search_query)
        default_prompt = FRAMEWORK_PROMPT if kind is None and entity_id is None and not selected_text else ENTRY_PROMPT
        output, citations = await self._generate(
            snapshot,
            prompt=prompt.strip() or default_prompt,
            mode="edit",
            entity_id=entity_id,
            context_entity_id=context_entity_id,
            kind=kind,
            selected_text=selected_text,
            sources=sources,
        )
        if not output.operations:
            raise ValidationError("AI 没有生成可应用的变更，请补充创作要求后重试")
        operations = self._prepare_operations(snapshot, output.operations)
        _validate(snapshot, operations, self.registry)
        return Proposal(
            id=new_authoring_proposal_id(),
            world_id=world_id,
            session_id=None,
            status="pending",
            summary=output.answer,
            operations=operations,
            citations=citations,
            base_revision=snapshot.revision,
            created_at=self.clock.now(),
        )

    def _prepare_operations(self, snapshot: WorldSnapshot, operations: tuple[Operation, ...]) -> tuple[Operation, ...]:
        result: list[Operation] = []
        entities = {e.id: e for e in snapshot.entities}
        facts = {f.id: f for f in snapshot.facts}
        for op in operations:
            before = None
            if op.action == "update_entity" and op.entity_id is not None and op.entity_id in entities:
                e = entities[op.entity_id]
                profile = (
                    ProfileDraft(
                        persona=e.profile.persona,
                        voice=e.profile.voice,
                        motivation=e.profile.motivation,
                        initial_beliefs=e.profile.initial_beliefs,
                        play_notes=e.profile.play_notes,
                    )
                    if e.profile
                    else None
                )
                before = BeforeState(name=e.name, summary=e.summary, aliases=e.aliases, profile=profile)
            elif op.action == "revise_fact" and op.fact_id is not None and op.fact_id in facts:
                fact = facts[op.fact_id]
                before = BeforeState(
                    statement=fact.statement,
                    knowledge=KnowledgeDraft(scope=fact.knowledge.scope, known_by=fact.knowledge.known_by),
                )
            elif op.action == "update_world":
                before = BeforeState(name=snapshot.world.name, description=snapshot.world.description)
            result.append(op.model_copy(update={"before": before}))
        return tuple(result)

    async def prepare_reply(
        self,
        session_id: AuthoringSessionId,
        *,
        content: str,
        mode: AuthoringMode = "edit",
        entity_id: EntityId | None = None,
        context_entity_id: EntityId | None = None,
        selected_text: str = "",
        web_search: bool = False,
        search_query: str = "",
        on_output: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> PreparedReply:
        """生成一轮对话的回复与（编辑模式下的）提案；不落库（调用方在短写事务里 ``save_reply``）。"""
        if not content.strip():
            raise ValidationError("请输入问题或创作要求")
        session = await self.get_session(session_id)
        if on_status is not None:
            on_status("正在读取世界资料…")
        snapshot = await self.snapshot(session.world_id)
        _check_targets(snapshot, entity_id, context_entity_id)
        if web_search and on_status is not None:
            on_status("正在检索补充资料…")
        sources = await self._sources(web_search=web_search, search_query=search_query)
        history = await self.authoring_messages.by_session(session_id)
        output, citations = await self._generate(
            snapshot,
            prompt=content,
            mode=mode,
            entity_id=entity_id,
            context_entity_id=context_entity_id,
            kind=None,
            selected_text=selected_text,
            sources=sources,
            history=history,
            proposals=await self.authoring_proposals.by_session(session_id),
            session=session,
            on_output=on_output,
            on_status=on_status,
        )
        proposal = None
        if output.operations:
            operations = self._prepare_operations(snapshot, output.operations)
            _validate(snapshot, operations, self.registry)
            proposal = Proposal(
                id=new_authoring_proposal_id(),
                world_id=session.world_id,
                session_id=session.id,
                status="pending",
                summary=output.answer,
                operations=operations,
                citations=citations,
                base_revision=snapshot.revision,
                created_at=self.clock.now(),
            )
        return PreparedReply(
            session=session,
            content=content,
            output=output,
            proposal=proposal,
            citations=citations,
            last_message_id=history[-1].id if history else None,
        )

    # -------------------------------------------------------------- 写入（调用方开短写事务）
    async def save_reply(self, prepared: PreparedReply) -> MessageResult:
        session = await self.get_session(prepared.session.id)
        history = await self.authoring_messages.by_session(session.id)
        if (history[-1].id if history else None) != prepared.last_message_id:
            raise _conflict("这段对话已有新消息，请重试")
        now = self.clock.now()
        user = AuthoringMessage(
            id=new_authoring_message_id(), session_id=session.id, role="user", content=prepared.content, created_at=now
        )
        message = AuthoringMessage(
            id=new_authoring_message_id(),
            session_id=session.id,
            role="assistant",
            content=prepared.output.answer,
            citations=prepared.citations,
            proposal_id=prepared.proposal.id if prepared.proposal else None,
            created_at=now,
        )
        if prepared.proposal:
            await self.save_proposal(prepared.proposal)
        await self.authoring_messages.add(user)
        await self.authoring_messages.add(message)
        session = replace(
            session,
            updated_at=now,
            title=prepared.content[:60] if not history and session.title == "创作对话" else session.title,
        )
        await self.authoring_sessions.save(session)
        logger.info(
            "authoring reply saved session=%s proposal=%s",
            session.id,
            prepared.proposal.id if prepared.proposal else None,
        )
        return MessageResult(session=session, message=message, proposal=prepared.proposal)

    async def save_proposal(self, proposal: Proposal) -> Proposal:
        await self.world_service.get_world(proposal.world_id)
        await self.authoring_proposals.add(proposal)
        logger.info(
            "authoring proposal saved proposal=%s world=%s operations=%d",
            proposal.id,
            proposal.world_id,
            len(proposal.operations),
        )
        return proposal

    # -------------------------------------------------------------- 审阅
    async def list_proposals(self, world_id: WorldId, *, status: ProposalStatus | None = None) -> tuple[Proposal, ...]:
        """世界下最近的提案（新 → 旧，最多 100 份）；``status`` 在查询里过滤，旧的待审提案不会被挤出列表。"""
        await self.world_service.get_world(world_id)
        return await self.authoring_proposals.by_world(world_id, status=status)

    async def get_proposal(self, proposal_id: AuthoringProposalId) -> Proposal:
        proposal = await self.authoring_proposals.get(proposal_id)
        if proposal is None:
            raise NotFound("创作提案", proposal_id)
        await self.world_service.get_world(proposal.world_id)
        return proposal

    async def validate_operations(self, world_id: WorldId, operations: tuple[Operation, ...]) -> None:
        _validate(await self.snapshot(world_id), operations, self.registry)

    async def apply(
        self,
        proposal_id: AuthoringProposalId,
        *,
        operation_indexes: tuple[int, ...] | None = None,
        expected_revision: int | None = None,
    ) -> Proposal:
        proposal = await self.get_proposal(proposal_id)
        if proposal.status == "applied":
            return proposal
        _check_reviewable(proposal, expected_revision)
        snapshot = await self.snapshot(proposal.world_id)
        if snapshot.revision != proposal.base_revision:
            raise _conflict("世界观资料已有修改，请重新生成提案后审阅")
        indexes = _selected_indexes(proposal, operation_indexes)
        _validate(snapshot, tuple(proposal.operations[i] for i in indexes), self.registry)
        applied = replace(
            proposal,
            status="applied",
            resolved_at=self.clock.now(),
            applied_operation_indexes=indexes,
            result_ids=await self._apply_operations(proposal, indexes),
        )
        if not await self.authoring_proposals.update_pending(applied, expected_revision=proposal.revision):
            raise _conflict("提案已被其他页面处理，请刷新后查看")
        logger.info("authoring proposal applied proposal=%s operations=%s", applied.id, indexes)
        return applied

    async def _apply_operations(self, proposal: Proposal, indexes: tuple[int, ...]) -> tuple[str, ...]:
        """按所选下标写入世界；返回每项变更产生 / 修改的对象 id（与 ``indexes`` 同序）。"""
        remap: dict[str, EntityId] = {e.id: e.id for e in await self.entities.list(proposal.world_id)}
        result_ids: dict[int, str] = {}
        # 先建实体：同批的关系可以按名字引用所选的新实体。
        for i in indexes:
            op = proposal.operations[i]
            if op.action == "create_entity":
                entity = await self.entity_service.create_entity(
                    proposal.world_id,
                    kind=op.kind or "concept",
                    name=op.name or "",
                    aliases=op.aliases or (),
                    summary=op.summary or "",
                    profile=_profile(op.profile),
                )
                remap[op.name or ""] = entity.id
                result_ids[i] = entity.id
        for i in indexes:
            op = proposal.operations[i]
            if op.action != "create_entity":
                result_ids[i] = await self._apply_existing(proposal.world_id, op, remap)
        return tuple(result_ids[i] for i in indexes)

    async def _apply_existing(self, world_id: WorldId, op: Operation, remap: dict[str, EntityId]) -> str:
        if op.action == "update_entity":
            if op.entity_id is None:
                raise ValidationError("词条修改需要指定当前世界的词条")
            entity = await self.entity_service.update_entity(
                op.entity_id,
                name=op.name,
                summary=op.summary,
                aliases=list(op.aliases) if op.aliases is not None else None,
                profile=_profile(op.profile),
            )
            return entity.id
        elif op.action == "update_world":
            world = await self.world_service.update_world(world_id, name=op.name, description=op.description)
            return world.id
        elif op.action in ("create_fact", "revise_fact"):
            triple = (
                Triple(
                    subject=remap[op.subject],
                    predicate=op.predicate,
                    object=remap[op.object],
                )
                if op.subject and op.predicate and op.object
                else None
            )
            if op.action == "create_fact":
                fact = await self.fact_service.create_handwritten_fact(
                    world_id,
                    statement=op.statement or "",
                    structured=triple,
                    registry=self.registry,
                    tags=("AI 辅助创作",),
                    knowledge=Knowledge(**op.knowledge.model_dump()) if op.knowledge else None,
                )
            else:
                if op.fact_id is None:
                    raise ValidationError("设定修订需要指定当前世界的设定")
                fact = await self.fact_service.revise_fact(
                    op.fact_id, statement=op.statement or "", structured=triple, registry=self.registry
                )
            return fact.id
        raise ValidationError("不支持的变更操作")

    async def update_proposal(
        self, proposal_id: AuthoringProposalId, *, operations: tuple[Operation, ...], expected_revision: int
    ) -> Proposal:
        proposal = await self.get_proposal(proposal_id)
        if proposal.status != "pending":
            raise _conflict("只有待审阅的提案可以编辑")
        if proposal.revision != expected_revision:
            raise _conflict("提案已被编辑，请刷新后再修改")
        if len(operations) != len(proposal.operations):
            raise ValidationError("编辑提案不能增删操作；请重新生成")
        edited: list[Operation] = []
        for original, revised in zip(proposal.operations, operations, strict=True):
            if (original.action, original.entity_id, original.fact_id) != (
                revised.action,
                revised.entity_id,
                revised.fact_id,
            ):
                raise ValidationError("编辑提案不能改变操作类型或目标")
            edited.append(revised.model_copy(update={"before": original.before}))
        await self.validate_operations(proposal.world_id, tuple(edited))
        updated = replace(proposal, operations=tuple(edited), revision=proposal.revision + 1)
        if not await self.authoring_proposals.update_pending(updated, expected_revision=expected_revision):
            raise _conflict("提案已被编辑，请刷新后再修改")
        logger.info("authoring proposal edited proposal=%s revision=%d", updated.id, updated.revision)
        return updated

    async def reject(self, proposal_id: AuthoringProposalId) -> Proposal:
        proposal = await self.get_proposal(proposal_id)
        if proposal.status == "applied":
            raise _conflict("这份提案已经应用")
        if proposal.status == "rejected":
            return proposal
        rejected = replace(proposal, status="rejected", resolved_at=self.clock.now())
        if not await self.authoring_proposals.update_pending(rejected, expected_revision=proposal.revision):
            raise _conflict("提案已被其他页面处理，请刷新后查看")
        logger.info("authoring proposal rejected proposal=%s", rejected.id)
        return rejected


def _check_reviewable(proposal: Proposal, expected_revision: int | None) -> None:
    """只有待审提案能采纳；带了版本号就必须等于当前版本，没带则只允许从未编辑过的提案（防止采纳没看过的改动）。"""
    if proposal.status != "pending":
        raise _conflict("这份提案已经被拒绝")
    if (expected_revision is None and proposal.revision > 0) or (
        expected_revision is not None and expected_revision != proposal.revision
    ):
        raise _conflict("提案已被编辑，请重新查看变更后应用")


def _selected_indexes(proposal: Proposal, operation_indexes: tuple[int, ...] | None) -> tuple[int, ...]:
    indexes = tuple(range(len(proposal.operations))) if operation_indexes is None else operation_indexes
    if not indexes or len(set(indexes)) != len(indexes) or any(i < 0 or i >= len(proposal.operations) for i in indexes):
        raise ValidationError("请选择有效且不重复的变更")
    return indexes


def _check_targets(snapshot: WorldSnapshot, entity_id: EntityId | None, context_entity_id: EntityId | None) -> None:
    """修改目标与选词来源都必须是当前世界的活跃词条（在联网检索和模型调用之前检查）。"""
    active = {e.id for e in snapshot.entities if e.status == "active"}
    if entity_id and entity_id not in active:
        raise ValidationError("目标词条不在当前世界中或已归档")
    if context_entity_id and context_entity_id not in active:
        raise ValidationError("上下文词条不在当前世界中或已归档")


def _validate(snapshot: WorldSnapshot, operations: tuple[Operation, ...], registry: PredicateRegistry) -> None:
    entities = {e.id: e for e in snapshot.entities if e.status == "active"}
    facts = {f.id: f for f in snapshot.facts}
    new_names = {op.name for op in operations if op.action == "create_entity" and op.name}
    for op in operations:
        _validate_knowledge(op, entities)
        _validate_operation(op, entities, facts, new_names, registry)


def _entity_excerpt(entity: Entity) -> str:
    kinds = {"character": "人物", "place": "地点", "item": "物品", "faction": "组织", "concept": "概念"}
    parts = [kinds[entity.kind], entity.summary]
    if entity.aliases:
        parts.append("别名：" + "、".join(entity.aliases))
    if entity.profile:
        p = entity.profile
        parts.extend(
            (
                "性格：" + p.persona,
                "表达方式：" + p.voice,
                "动机：" + p.motivation,
                "初始认知：" + "；".join(p.initial_beliefs),
                "扮演备注：" + p.play_notes,
            )
        )
    return "\n".join(parts)


def _validate_operation(
    op: Operation,
    entities: dict[EntityId, Entity],
    facts: dict[FactId, Fact],
    new_names: set[str],
    registry: PredicateRegistry,
) -> None:
    fields = {
        "create_entity": {"kind", "name", "summary", "aliases", "profile"},
        "update_entity": {"entity_id", "name", "summary", "aliases", "profile"},
        "update_world": {"name", "description"},
        "create_fact": {"statement", "subject", "predicate", "object", "knowledge"},
        "revise_fact": {"fact_id", "statement", "subject", "predicate", "object"},
    }
    unexpected = set(op.model_dump(exclude_none=True)) - fields[op.action] - {"action", "before"}
    if unexpected:
        raise ValidationError("变更包含不适用的字段", {"fields": sorted(unexpected)})
    if op.action == "create_entity":
        if not op.kind or not op.name or not op.name.strip():
            raise ValidationError("新词条需要名称和类型")
        if op.profile and op.kind != "character":
            raise ValidationError("只有人物可以有角色档案")
    elif op.action == "update_entity":
        _validate_entity_update(op, entities)
    elif op.action == "update_world":
        if op.name is None and op.description is None:
            raise ValidationError("世界介绍修改没有内容")
        if op.name is not None and not op.name.strip():
            raise ValidationError("世界名称不能为空")
    elif op.action in ("create_fact", "revise_fact"):
        _validate_fact(op, entities, facts, new_names, registry)


def _validate_entity_update(op: Operation, entities: dict[EntityId, Entity]) -> None:
    if op.entity_id is None or op.entity_id not in entities:
        raise ValidationError("只能修改当前世界中的活跃词条")
    if op.name is not None and not op.name.strip():
        raise ValidationError("词条名称不能为空")
    if op.profile and entities[op.entity_id].kind != "character":
        raise ValidationError("只有人物可以有角色档案")
    if all(value is None for value in (op.name, op.summary, op.aliases, op.profile)):
        raise ValidationError("词条修改没有内容")


def _validate_fact(
    op: Operation,
    entities: dict[EntityId, Entity],
    facts: dict[FactId, Fact],
    new_names: set[str],
    registry: PredicateRegistry,
) -> None:
    if not op.statement or not op.statement.strip():
        raise ValidationError("设定语句不能为空")
    if op.action == "revise_fact" and op.fact_id not in facts:
        raise ValidationError("只能修订当前世界中仍生效的世界设定")
    triple = (op.subject, op.predicate, op.object)
    if not any(triple):
        return
    if not all(triple):
        raise ValidationError("关系必须包括主语、谓词和宾语")
    if op.subject not in entities and op.subject not in new_names:
        raise ValidationError("关系主语不在当前世界或所选变更中")
    if op.object not in entities and op.object not in new_names:
        raise ValidationError("关系宾语不在当前世界或所选变更中")
    if op.predicate is None:
        raise ValidationError("关系必须包括主语、谓词和宾语")
    spec = registry.get(op.predicate)
    if spec is None:
        raise ValidationError(
            f"谓词不在词表中：{op.predicate}", {"predicate": op.predicate, "allowed": registry.names()}
        )
    if spec.object_kind == "literal":
        raise ValidationError(f"谓词 {op.predicate} 的宾语必须是字面量", {"predicate": op.predicate})


def _validate_knowledge(op: Operation, entities: dict[EntityId, Entity]) -> None:
    if op.knowledge is None:
        return
    if op.action != "create_fact":
        raise ValidationError("只有新增设定可以指定知晓范围；修订会保留原有范围")
    if op.knowledge.scope == "common" and op.knowledge.known_by:
        raise ValidationError("公共知识不需要列出知晓者")
    for entity_id in op.knowledge.known_by:
        if entity_id not in entities or entities[entity_id].kind != "character":
            raise ValidationError("知晓者必须是当前世界中的活跃人物")


def _fact_excerpt(fact: Fact, names: dict[str, str], registry: PredicateRegistry) -> str:
    if fact.knowledge.scope == "common":
        scope = "知晓范围：公开"
    elif fact.knowledge.known_by:
        scope = "知晓范围：作者及指定人物（" + "、".join(names.get(i, i) for i in fact.knowledge.known_by) + "）"
    else:
        scope = "知晓范围：仅作者"
    parts = [scope, fact.statement]
    if fact.structured:
        t = fact.structured
        spec = registry.get(t.predicate)
        label = spec.label_zh if spec else t.predicate
        obj = names.get(t.object, t.object) if isinstance(t.object, str) else t.object.get("literal", "")
        parts.append("关系：" + names.get(t.subject, t.subject) + " → " + label + " → " + obj)
    return "\n".join(parts)
