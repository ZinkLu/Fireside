"""Authoring service tests for search, templates, proposals, conditional updates and the tool requirement."""

import json
from types import SimpleNamespace

import pytest
from fireside.agents.service.templates import AgentTemplateService, RepoTemplateSource
from fireside.agents.service.traces import RepoTraceSink
from fireside.agents.host import AgentHost
from fireside.agents.loop import LoopResult, PrefixedToolNames
from fireside.agents.tool_host import ToolHost
from fireside.models.authoring import AuthoringAnswer, Citation, SearchCapabilities
from fireside.authoring.web_search import WebSearch
from fireside.authoring.service.authoring import AuthoringService
from fireside.authoring.config import AuthoringConfig
from fireside_kernel.errors import DomainError, ValidationError
from fireside.models.ids import new_authoring_proposal_id
from fireside.models.llm import Message
from fireside.store.orm.transaction import transaction_scope
from fireside.store.orm.session import close_current_session
from tests.support.env import make_env, seed


class RecordingLoop:
    """Capture the request, create the configured documents through the tools and answer."""

    def __init__(self, answer: str, *, creates: tuple[str, ...] = ()) -> None:
        self.answer = answer
        self.creates = creates
        self.calls = []

    name = "pydantic_ai"
    tool_names = PrefixedToolNames()

    async def run(self, request, capture):
        self.calls.append(
            (
                request.purpose,
                [Message(role="system", content=request.instructions), Message(role="user", content=request.prompt)],
                request.ctx,
            )
        )
        self.request = request
        host = ToolHost.for_request(request)
        if any(t.name == "create_document" for t in request.tools):
            for name in self.creates:
                reply = await host.call("create_document", {"name": name, "doc_type": "text", "content": ""})
                assert not reply.is_error, reply.text
        return LoopResult(output=AuthoringAnswer(answer=self.answer), requests=1, usage=None, messages_json=None)


class FakeSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def capabilities(self) -> SearchCapabilities:
        return SearchCapabilities(provider="fake", available=True, label="Test search")

    async def search(self, query: str) -> tuple[Citation, ...]:
        self.queries.append(query)
        return (
            Citation(kind="web", id="web_1", label="Reference", excerpt="Harbor records", url="https://example.com/a"),
        )


@pytest.fixture
async def ctx(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    gateway = RecordingLoop("Ready for review.", creates=("Lighthouse",))
    search = FakeSearch()
    env.container.bind_instance(
        AgentHost,
        AgentHost(
            SimpleNamespace(
                clock=env.clock,
                resolve_model=lambda purpose, ctx: SimpleNamespace(id=ctx.model_override or "test:default"),
                require_tools=lambda spec: spec,
            ),
            loop=gateway,
            templates=await env.load(RepoTemplateSource),
            traces=await env.load(RepoTraceSink),
        ),
    )
    env.container.bind_instance(AuthoringConfig, AuthoringConfig())
    env.container.bind_instance(WebSearch, search)
    try:
        yield env, s, gateway, search, await env.load(AuthoringService)
    finally:
        await close_current_session()
        await env.db.dispose()


async def test_web_search_goes_through_the_injected_port_and_needs_an_explicit_query(ctx):
    env, s, gateway, search, svc = ctx
    with pytest.raises(DomainError):
        await svc.generate(s.world_id, prompt="Add a lighthouse.", web_search=True, search_query="  ")
    assert search.queries == [] and gateway.calls == []
    proposal = await svc.generate(
        s.world_id, prompt="Add a lighthouse.", web_search=True, search_query="lighthouse history"
    )
    assert search.queries == ["lighthouse history"]
    payload = json.loads(gateway.calls[0][1][-1].content)
    assert any(c["id"] == "web_1" for c in payload["web_results"])
    assert any(c.kind == "web" for c in proposal.citations)
    await svc.generate(s.world_id, prompt="Search the web for lighthouse records.")
    assert search.queries == ["lighthouse history"]
    assert svc.capabilities().provider == "fake"


async def test_model_and_system_prompt_come_from_the_authoring_assistant_template(ctx):
    env, s, gateway, _, svc = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", model="test:default", system_prompt="TEMPLATE_RULE")
    await svc.generate(s.world_id, prompt="Add a lighthouse.")
    purpose, messages, call_ctx = gateway.calls[-1]
    assert purpose == "authoring_generate" and call_ctx.model_override == "test:default"
    assert messages[0].role == "system" and messages[0].content.rstrip().endswith("TEMPLATE_RULE")


async def test_status_filter_runs_in_the_query_so_old_pending_proposals_stay_listed(ctx):
    env, s, _, _, svc = ctx
    pending = await svc.generate(s.world_id, prompt="Add a lighthouse.")
    async with transaction_scope():
        await svc.save_proposal(pending)
        for _ in range(101):
            await env.repos.authoring_proposals.add(
                pending.model_copy(update={"id": new_authoring_proposal_id(), "status": "rejected"})
            )
    listed = await svc.list_proposals(s.world_id, status="pending")
    assert [p.id for p in listed] == [pending.id]
    assert len(await svc.list_proposals(s.world_id)) == 100


async def test_proposal_writes_are_conditional_on_pending_status_and_revision(ctx):
    env, s, _, _, svc = ctx
    proposal = await svc.generate(s.world_id, prompt="Add a lighthouse.")
    async with transaction_scope():
        await svc.save_proposal(proposal)
        edited = await svc.update_proposal(proposal.id, operations=proposal.operations, expected_revision=0)
        assert edited.revision == 1
        stale = edited.model_copy(update={"revision": 2})
        assert not await env.repos.authoring_proposals.update_pending(stale, expected_revision=0)
        rejected = await svc.reject(proposal.id)
        assert not await env.repos.authoring_proposals.update_pending(
            rejected.model_copy(update={"status": "applied"}), expected_revision=1
        )
    assert (await svc.get_proposal(proposal.id)).status == "rejected"


async def test_session_picks_up_the_current_model(ctx):
    env, seeded, loop, _, service = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", model="anthropic:first")
        session = await service.create_session(seeded.world_id)
        await templates.update_template("authoring_assistant", model="anthropic:second")
    await service.prepare_reply(session.id, content="Develop the setting")
    assert loop.request.ctx.model_override == "anthropic:second"


def test_default_authoring_config_applies_strictly_and_ignores_the_retired_context_keys():
    assert AuthoringConfig().apply_strategy == "strict"
    retired = {"context_strategy": "static", "max_context_chars": 60000}
    assert AuthoringConfig.model_validate(retired) == AuthoringConfig()


async def test_tools_read_full_documents_only_in_the_session_target(ctx):
    env, s, loop, _, svc = ctx
    await svc.generate(s.world_id, prompt="Review the character documents.")
    tools = {t.name: t for t in loop.request.tools}
    deps = loop.request.deps
    assert "brass key" in await tools["read_document"].func(deps, s.entity_ids["Mara"])
    with pytest.raises(DomainError):
        await tools["read_document"].func(deps, "ent_other_world")
    assert (await tools["find_documents"].func(deps, "Mara")).find(s.entity_ids["Mara"]) >= 0


async def test_prepare_reply_forwards_status_callback_to_the_loop_request(ctx):
    env, s, loop, _, svc = ctx
    async with transaction_scope():
        session = await svc.create_session(s.world_id)
    statuses: list[tuple[str, str, dict[str, str]]] = []
    await svc.prepare_reply(
        session.id, content="Develop the setting.", on_status=lambda msg, code, args: statuses.append((msg, code, args))
    )
    assert loop.request.on_tool_status is not None
    assert statuses == [
        ("Reading workspace", "reading_workspace", {}),
        ("Generating reply", "generating_reply", {}),
        ("Creating document", "creating_document", {}),
        ("Creating document", "creating_document", {"name": "Lighthouse"}),
    ]
    assert {t.name: t.status for t in loop.request.tools} == {
        "list_folder": "Finding documents",
        "find_documents": "Finding documents",
        "search_text": "Finding documents",
        "read_document": "Reading document",
        "get_proposal": "Reading proposal",
        "edit_document": "Editing document",
        "insert_text": "Editing document",
        "write_document": "Editing document",
        "create_document": "Creating document",
        "set_document_fields": "Updating document",
        "edit_tree": "Organizing directory",
        "set_workspace_fields": "Updating workspace",
        "view_changes": "Reviewing changes",
        "discard_changes": "Discarding changes",
    }


async def test_the_brief_stays_small_however_large_the_target_document_is(ctx):
    env, seeded, loop, _, service = ctx
    from fireside.world.service.entities import EntityService

    async with transaction_scope():
        entity = await (await env.load(EntityService)).create_entity(
            seeded.world_id, name="Complete chronicle", body_markdown="Full text" * 16000
        )
    proposal = await service.generate(seeded.world_id, entity_id=entity.id, prompt="Edit the ending.")
    assert proposal.operations and len(loop.calls) == 1
    assert len(loop.request.prompt) < 4000


async def test_a_model_without_tool_calling_is_refused_before_any_work(ctx):
    env, seeded, loop, search, service = ctx

    def require_tools(spec):
        raise ValidationError("No tools", {"reason": "tools_unsupported", "model": spec.id})

    service.agent_host.gateway.require_tools = require_tools
    with pytest.raises(ValidationError) as refused:
        await service.generate(seeded.world_id, prompt="Add a lighthouse.", web_search=True, search_query="harbor")
    assert refused.value.details == {"reason": "tools_unsupported", "model": "test:default"}
    async with transaction_scope():
        session = await service.create_session(seeded.world_id)
    for mode in ("ask", "edit"):
        with pytest.raises(ValidationError, match="No tools"):
            await service.prepare_reply(
                session.id, content="Develop the setting.", mode=mode, web_search=True, search_query="harbor"
            )
    assert loop.calls == [] and search.queries == []
    assert not (await service.session_detail(session.id)).messages
