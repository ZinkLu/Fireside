"""四种辅助模型调用也必须进入其业务资源的账本。全部使用离线模型。"""

import asyncio

from fireside_curation.domain.candidate import FactCandidate
from fireside_kernel.attribution import ModelAttribution
from fireside_llm import InMemorySecretsStore, LlmConfig, UsageQuery, build_gateway
from fireside_server.adapters import LlmActionClassifier, LlmModalRewriter, LlmOocClassifier, LlmSemanticJudge
from fireside_store import transaction_scope
from fireside_store.testing import make_env, seed


def test_post_commit_prewarm_retains_world_branch_and_act(client, monkeypatch):
    from fireside_memory.application.hydration import HydrationService

    story = client.post("/api/v1/samples/gray-harbor/install?fresh=true").json()

    async def check():
        finished = asyncio.Event()
        captured = []

        async def prewarm(self, act_id, attribution):
            captured.append((act_id, attribution))
            finished.set()
            return 1

        monkeypatch.setattr(HydrationService, "prewarm", prewarm)
        client.container.config.memory.prewarm = True
        client.container.after_commit(story["act_id"])
        await asyncio.wait_for(finished.wait(), timeout=3)
        return captured[0]

    act_id, attribution = client.portal.call(check)
    assert act_id == story["act_id"]
    assert (attribution.world_id, attribution.channel_id, attribution.branch_id, attribution.act_id) == (
        story["world_id"],
        story["channel_id"],
        story["branch_id"],
        story["act_id"],
    )
    # Commit-triggered background work is not billed to an already completed run.
    assert attribution.run_id is None


async def test_auxiliary_calls_preserve_resource_attribution(tmp_path):
    env = await make_env(tmp_path)
    try:
        story = await seed(env)
        gateway = build_gateway(
            LlmConfig(model="test"),
            repos=env.repos,
            transaction=transaction_scope,
            clock=env.clock,
            secrets=InMemorySecretsStore(),
        )
        attribution = ModelAttribution(
            world_id=story.world_id,
            channel_id=story.channel_id,
            branch_id=story.branch_id,
            act_id=story.act_id,
            run_id="run_context",
            job_id="tsk_context",
        )
        await LlmActionClassifier(gateway).classify(["他们聊了港口。"], ["低声交谈"], attribution=attribution)
        await LlmOocClassifier(gateway).classify([], attribution=attribution)
        await LlmModalRewriter(gateway).to_conditionals(["港口封锁"], "若守卫留下", attribution=attribution)
        candidate = FactCandidate(
            id="cand_context",
            act_id=story.act_id,
            channel_id=story.channel_id,
            world_id=story.world_id,
            statement="港口已经开放",
            author_role="system",
            default_layer="channel",
            created_at=env.clock.now(),
        )
        await LlmSemanticJudge(gateway).judge(
            candidate, await env.repos.facts.by_world(story.world_id), attribution=attribution
        )
        records = await env.repos.usage.list(UsageQuery(), limit=1000)
        assert {r.purpose for r in records} == {"classify_action", "classify_ooc", "fold_rewrite", "conflict_semantic"}
        assert all(
            (r.world_id, r.channel_id, r.branch_id, r.act_id, r.run_id, r.job_id)
            == (story.world_id, story.channel_id, story.branch_id, story.act_id, "run_context", "tsk_context")
            for r in records
        )
        total = await env.repos.usage.aggregate(UsageQuery())
        for query in (
            UsageQuery(world_id=story.world_id),
            UsageQuery(channel_id=story.channel_id),
            UsageQuery(act_id=story.act_id),
            UsageQuery(run_id="run_context"),
            UsageQuery(job_id="tsk_context"),
        ):
            assert await env.repos.usage.aggregate(query) == total
        gateway.close()
    finally:
        await env.db.dispose()
