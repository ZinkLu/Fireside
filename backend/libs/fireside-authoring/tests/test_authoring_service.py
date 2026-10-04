"""创作助手用例：检索端口注入、角色模板接入、提案列表过滤与条件更新（HTTP 全流程见 backend/tests/test_authoring.py）。"""

from dataclasses import replace

import pytest
from fireside_agents.application import AgentTemplateService
from fireside_authoring import AuthoringOutput, Citation, GenerationRequest, Operation, SearchCapabilities, WebSearch
from fireside_authoring.application import AuthoringService
from fireside_authoring.config import AuthoringConfig
from fireside_kernel.errors import DomainError
from fireside_kernel.ids import new_authoring_proposal_id
from fireside_llm import Gateway, Usage
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env, seed
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry


class RecordingGateway:
    """只记录调用、返回给定输出的网关替身（创作助手只用 ``call``）。"""

    def __init__(self, output: AuthoringOutput) -> None:
        self.output = output
        self.calls = []

    async def call(self, purpose, messages, *, ctx, output_schema=None, **kwargs):
        self.calls.append((purpose, list(messages), ctx))
        return self.output, Usage(model="test:default")


class FakeSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def capabilities(self) -> SearchCapabilities:
        return SearchCapabilities(provider="fake", available=True, label="假检索")

    async def search(self, query: str) -> tuple[Citation, ...]:
        self.queries.append(query)
        return (Citation(kind="web", id="web_1", label="资料", excerpt="港口资料", url="https://example.com/a"),)


@pytest.fixture
async def ctx(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    gateway = RecordingGateway(
        AuthoringOutput(answer="请审阅", operations=(Operation(action="create_entity", kind="place", name="灯塔"),))
    )
    search = FakeSearch()
    env.container.bind_instance(Gateway, gateway)
    env.container.bind_instance(AuthoringConfig, AuthoringConfig())
    env.container.bind_instance(PredicateRegistry, DEFAULT_REGISTRY)
    env.container.bind_instance(WebSearch, search)
    try:
        yield env, s, gateway, search, await env.load(AuthoringService)
    finally:
        await close_current_session()
        await env.db.dispose()


async def test_web_search_goes_through_the_injected_port_and_needs_an_explicit_query(ctx):
    env, s, gateway, search, svc = ctx
    with pytest.raises(DomainError):
        await svc.generate(s.world_id, prompt="补一座灯塔", web_search=True, search_query="  ")
    assert search.queries == [] and gateway.calls == []
    proposal = await svc.generate(s.world_id, prompt="补一座灯塔", web_search=True, search_query="灯塔 历史")
    assert search.queries == ["灯塔 历史"]
    request = GenerationRequest.model_validate_json(gateway.calls[0][1][-1].content)
    assert any(c.id == "web_1" for c in request.sources)
    assert any(c.kind == "web" for c in proposal.citations)
    assert svc.capabilities().provider == "fake"


async def test_model_and_system_prompt_come_from_the_authoring_assistant_template(ctx):
    env, s, gateway, _, svc = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", model="test:default", system_prompt="TEMPLATE_RULE")
    await svc.generate(s.world_id, prompt="补一座灯塔")
    purpose, messages, call_ctx = gateway.calls[-1]
    assert purpose == "authoring_generate" and call_ctx.model_override == "test:default"
    assert messages[0].role == "system" and messages[0].content.rstrip().endswith("TEMPLATE_RULE")


async def test_status_filter_runs_in_the_query_so_old_pending_proposals_stay_listed(ctx):
    env, s, _, _, svc = ctx
    pending = await svc.generate(s.world_id, prompt="补一座灯塔")
    async with transaction_scope():
        await svc.save_proposal(pending)
        for _ in range(101):  # 之后又有 101 份已处理的提案，最近 100 份里一份待审都没有
            await env.repos.authoring_proposals.add(replace(pending, id=new_authoring_proposal_id(), status="rejected"))
    listed = await svc.list_proposals(s.world_id, status="pending")
    assert [p.id for p in listed] == [pending.id]
    assert len(await svc.list_proposals(s.world_id)) == 100


async def test_proposal_writes_are_conditional_on_pending_status_and_revision(ctx):
    env, s, _, _, svc = ctx
    proposal = await svc.generate(s.world_id, prompt="补一座灯塔")
    async with transaction_scope():
        await svc.save_proposal(proposal)
        edited = await svc.update_proposal(proposal.id, operations=proposal.operations, expected_revision=0)
        assert edited.revision == 1
        stale = replace(edited, revision=2)
        assert not await env.repos.authoring_proposals.update_pending(stale, expected_revision=0)
        rejected = await svc.reject(proposal.id)
        assert not await env.repos.authoring_proposals.update_pending(
            replace(rejected, status="applied"), expected_revision=1
        )
    assert (await svc.get_proposal(proposal.id)).status == "rejected"
