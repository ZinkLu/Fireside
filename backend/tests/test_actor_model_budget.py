"""角色模型覆盖必须同步到实际装填窗口、bench 观测和费用记录。"""

from dataclasses import replace

import pytest
from fireside_agents.application import AgentProfileService, AgentTemplateService
from fireside_cli.bench_observations import ObservingActor
from fireside_llm import UsageQuery
from fireside_rehearsal.application import ActService, RunService
from fireside_rehearsal.domain.model import ActPlan, Phase
from fireside_server import Container, load_settings
from fireside_server.composition import CompositionService
from fireside_store import transaction_scope


@pytest.mark.parametrize(
    ("profile_model", "key_act", "expected_model", "expected_window"),
    [
        (None, False, "test:template-window", 12_000),
        ("test:seat-window", False, "test:seat-window", 8_000),
        ("test:seat-window", True, "test:key-window", 16_000),
    ],
)
async def test_actor_budget_observation_and_usage_use_effective_model(
    tmp_path, monkeypatch, profile_model, key_act, expected_model, expected_window
):
    c = Container(load_settings([], home=tmp_path, overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        base = c.gateway.catalog.require("test:default")
        for model, window in (
            ("test:template-window", 12_000),
            ("test:seat-window", 8_000),
            ("test:key-window", 16_000),
        ):
            c.gateway.catalog.register(replace(base, id=model, context_window=window))
        ids, _ = await (await c.load(CompositionService)).install_sample("gray-harbor", fresh=True)
        seat = next(s for s in await c.repos.seats.by_channel(ids.channel_id) if s.entity_id)
        async with transaction_scope():
            await (await c.load(AgentTemplateService)).update_template(
                "actor", model="test:template-window", key_act_model="test:key-window"
            )
            if profile_model:
                await (await c.load(AgentProfileService)).upsert_profile(
                    ids.channel_id, role="actor", seat_id=seat.id, model=profile_model
                )
            await (await c.load(ActService)).update_draft(ids.act_id, is_key_act=key_act)
            run = await (await c.load(RunService)).start_run(
                ids.act_id, plan=ActPlan(phases=(Phase(rounds=1, seat_order=(seat.id,)),))
            )
        executor = await c.run_executor()
        observer = ObservingActor(actor=executor.actor, gateway=c.gateway)
        executor.actor = observer
        hydrate = executor.hydration.hydrate
        budgets = []

        async def capture(seat_id, act_id, upto_seq, budget, attribution):
            budgets.append((budget, attribution))
            return await hydrate(seat_id, act_id, upto_seq, budget, attribution)

        monkeypatch.setattr(executor.hydration, "hydrate", capture)
        done = await executor.execute(run.id)
        assert done.status == "succeeded", done.error
        assert len(budgets) == len(observer.turns) == 1
        budget, attribution = budgets[0]
        assert (budget.model_id, budget.context_window) == (expected_model, expected_window)
        # 派生记忆仍按自己的用途路由，不能被演员的模型覆盖污染。
        assert attribution.model_override is None
        assert (observer.turns[0].model, observer.turns[0].context_window) == (expected_model, expected_window)
        ledger = await c.repos.usage.list(UsageQuery(run_id=run.id))
        actors = [record for record in ledger if record.purpose == "actor_turn"]
        assert len(actors) == 1 and actors[0].model == expected_model
    finally:
        await c.shutdown()
