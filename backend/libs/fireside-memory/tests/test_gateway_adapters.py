"""网关实现按 §5.1 签名调用 Gateway.call（purpose distill / monologue，带 CallContext 归因）。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

llm = pytest.importorskip("fireside_llm")
if not hasattr(llm, "Message") or not hasattr(llm, "CallContext"):
    pytest.skip("fireside_llm public API not available yet", allow_module_level=True)


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    def call(self, purpose, messages, *, ctx, output_schema=None, max_tokens=None, temperature=None, timeout_s=None):
        self.calls.append((str(purpose), ctx))
        user = messages[-1].content
        return f"[{purpose}]{user[-20:]}", SimpleNamespace(tokens_in=1, tokens_out=1)

    def embed(self, texts, *, ctx):
        return [[float(len(t)), 1.0] for t in texts]

    def resolve_model(self, purpose, ctx):
        return SimpleNamespace(id=f"fake-{purpose}")

    def estimate_tokens(self, text, model_id=None):
        return len(text)


def test_hydrate_through_gateway(story_factory, helpers):
    from fireside_memory import Budget, HydrationService
    from fireside_store.repos.caches import SqliteCacheStore

    s = story_factory(["张三", "李四"])
    a1 = s.open_act()
    s.say(a1, "张三", "张三说：开门。")
    s.commit(a1)
    a2 = s.open_act()
    gw = FakeGateway()
    svc = HydrationService(gw, SqliteCacheStore(s.env.uow))
    ctx_attr = llm.CallContext(channel_id=s.channel_id, act_id=a2, run_id="run_1", seat_id=s.seats["李四"])
    with s.env.uow(readonly=True) as u:
        ctx = svc.hydrate(u, s.seats["李四"], a2, None, Budget(model_id="fake", context_window=100000), ctx_attr)
    purposes = [p for p, _ in gw.calls]
    assert purposes == ["distill", "monologue"]
    assert all(c is ctx_attr for _, c in gw.calls)
    assert ctx.memory_segments and ctx.memory_segments[0].text.startswith("[monologue]")


def test_hydrate_with_real_test_gateway(story_factory):
    """真实网关 + test 提供方：账本写入走网关自己的短事务；第二次 hydrate 在"调用即失败"下仍成功（全命中缓存）。"""
    from fireside_llm import InMemorySecretsStore, LlmConfig, build_gateway
    from fireside_llm.testing import TestProviderControl
    from fireside_memory import Budget, HydrationService
    from fireside_store.repos.caches import SqliteCacheStore

    s = story_factory(["张三", "李四"])
    a1 = s.open_act()
    s.say(a1, "张三", "张三说：开门。")
    p = s.private(a1, ["张三", "李四"])
    s.say(a1, "李四", "李四低声：钥匙在井里。", sub=p)
    s.commit(a1)
    a2 = s.open_act()
    gw = build_gateway(
        LlmConfig(model="test"), uow_factory=s.env.uow, clock=s.env.clock, secrets=InMemorySecretsStore()
    )
    svc = HydrationService(gw, SqliteCacheStore(s.env.uow))
    attr = llm.CallContext(channel_id=s.channel_id, act_id=a2, run_id="run_9", seat_id=s.seats["李四"])
    budget = Budget(model_id="test", context_window=32000)
    TestProviderControl.reset()
    try:
        with s.env.uow(readonly=True) as u:
            first = svc.hydrate(u, s.seats["李四"], a2, None, budget, attr)
        assert first.meta.llm_calls == 4  # 2 段 × (蒸馏 + 独白)
        with s.env.uow(readonly=True) as u:
            rows = u.usage.list(limit=100, run_id="run_9")
        assert {r.purpose for r in rows} == {"distill", "monologue"}
        TestProviderControl.forbid_all_calls()
        with s.env.uow(readonly=True) as u:
            again = svc.hydrate(u, s.seats["李四"], a2, None, budget, attr)
            est = svc.estimate(u, s.seats["张三"], a2, budget, attr)
        assert again.as_text() == first.as_text() and again.meta.llm_calls == 0
        assert est.pending_distills == 0 and est.pending_monologues == 2
    finally:
        TestProviderControl.reset()
