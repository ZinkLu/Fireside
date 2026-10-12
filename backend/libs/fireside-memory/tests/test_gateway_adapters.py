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

    async def call(
        self, purpose, messages, *, ctx, output_schema=None, max_tokens=None, temperature=None, timeout_s=None
    ):
        self.calls.append((str(purpose), ctx))
        user = messages[-1].content
        return f"[{purpose}]{user[-20:]}", SimpleNamespace(tokens_in=1, tokens_out=1)

    async def embed(self, texts, *, ctx):
        return [[float(len(t)), 1.0] for t in texts]

    def resolve_model(self, purpose, ctx):
        return SimpleNamespace(id=f"fake-{purpose}")

    def estimate_tokens(self, text, model_id=None):
        return len(text)


async def _gateway_service(env, gw, helpers):
    """组合根的生产接法：全部模型端口经网关实现。"""
    from fireside_memory import (
        GatewayCompactor,
        GatewayDistiller,
        GatewayEmbedder,
        GatewayMonologuer,
        GatewayTokenCounter,
        MemoryConfig,
    )

    cfg = MemoryConfig()
    return await helpers.build_service(
        env,
        config=cfg,
        distiller=GatewayDistiller(gw, cfg),
        monologuer=GatewayMonologuer(gw, cfg),
        compactor=GatewayCompactor(gw, cfg),
        embedder=GatewayEmbedder(gw, cfg),
        token_counter=GatewayTokenCounter(gw),
    )


async def test_hydrate_through_gateway(story_factory, helpers):
    from fireside_memory import Budget

    s = await story_factory(["张三", "李四"])
    a1 = await s.open_act()
    await s.say(a1, "张三", "张三说：开门。")
    await s.commit(a1)
    a2 = await s.open_act()
    gw = FakeGateway()
    svc = await _gateway_service(s.env, gw, helpers)
    ctx_attr = llm.CallContext(channel_id=s.channel_id, act_id=a2, run_id="run_1", seat_id=s.seats["李四"])
    ctx = await svc.hydrate(s.seats["李四"], a2, None, Budget(model_id="fake", context_window=100000), ctx_attr)
    purposes = [p for p, _ in gw.calls]
    assert purposes == ["distill", "monologue"]
    assert all(c is ctx_attr for _, c in gw.calls)
    assert ctx.memory_segments and ctx.memory_segments[0].text.startswith("[monologue]")


@pytest.mark.parametrize("max_tokens", [16, 600, 1200])
async def test_distill_budget_reaches_prompt_without_cutting_input_or_output(max_tokens):
    from fireside_memory import EventView, GatewayDistiller, MemoryConfig, Segment

    calls = []
    output = "完整输出，保留其归属与条件。" * 100

    class Gateway(FakeGateway):
        async def call(self, purpose, messages, **kwargs):
            calls.append((purpose, messages, kwargs))
            return output, None

    segment = Segment(
        act_id="act_budget",
        sub_channel_id="sub_private",
        kind="private",
        place_hint="西门",
        events=(
            EventView(
                id="evt_first",
                act_id="act_budget",
                sub_channel_id="sub_private",
                sub_channel_kind="private",
                seq=1,
                kind="action",
                speaker="甲",
                text="甲将铜钥匙交给乙，随后移到西门内。",
            ),
            EventView(
                id="evt_last",
                act_id="act_budget",
                sub_channel_id="sub_private",
                sub_channel_kind="private",
                seq=2,
                kind="speech",
                speaker="乙",
                text="丙说东门可能开着；若门能打开，我才交还钥匙。",
            ),
        ),
    )
    config = MemoryConfig(distill_max_tokens=max_tokens, temperature=0.4)
    ctx = llm.CallContext(run_id="run_budget")
    result = await GatewayDistiller(Gateway(), config).distill(segment, ctx)
    assert result == output  # The target is guidance; the adapter neither clips nor rejects text by length.
    purpose, messages, kwargs = calls[0]
    assert len(calls) == 1 and purpose == "distill" and kwargs["ctx"] is ctx
    assert kwargs["max_tokens"] == max_tokens and kwargs["temperature"] == 0.4
    assert f"输出上限为 {max_tokens} tokens" in messages[0].content
    assert f"约 {max_tokens // 2} tokens 为篇幅目标" in messages[0].content
    assert messages[1].content == f"场合：私下（西门）\n{segment.transcript()}"
    assert "[动作·私下]" in messages[1].content and messages[1].content.endswith(segment.events[-1].text)


async def test_hydrate_with_real_test_gateway(story_factory, helpers):
    """真实网关 + test 提供方：账本写入走网关自己的短事务；第二次 hydrate 在"调用即失败"下仍成功（全命中缓存）。"""
    from fireside_llm import InMemorySecretsStore, LlmConfig, UsageQuery, build_gateway
    from fireside_llm.testing import TestProviderControl
    from fireside_memory import Budget
    from fireside_store.orm.transaction import transaction_scope

    s = await story_factory(["张三", "李四"])
    a1 = await s.open_act()
    await s.say(a1, "张三", "张三说：开门。")
    p = await s.private(a1, ["张三", "李四"])
    await s.say(a1, "李四", "李四低声：钥匙在井里。", sub=p)
    await s.commit(a1)
    a2 = await s.open_act()
    gw = build_gateway(
        LlmConfig(model="test"),
        repos=s.repos,
        transaction=transaction_scope,
        clock=s.env.clock,
        secrets=InMemorySecretsStore(),
    )
    svc = await _gateway_service(s.env, gw, helpers)
    attr = llm.CallContext(channel_id=s.channel_id, act_id=a2, run_id="run_9", seat_id=s.seats["李四"])
    budget = Budget(model_id="test", context_window=32000)
    TestProviderControl.reset()
    try:
        first = await svc.hydrate(s.seats["李四"], a2, None, budget, attr)
        assert first.meta.llm_calls == 4  # 2 段 × (蒸馏 + 独白)
        rows = await s.repos.usage.list(UsageQuery(run_id="run_9"), limit=100)
        assert {r.purpose for r in rows} == {"distill", "monologue"}
        TestProviderControl.forbid_all_calls()
        again = await svc.hydrate(s.seats["李四"], a2, None, budget, attr)
        est = await svc.estimate(s.seats["张三"], a2, budget, attr)
        assert again.as_text() == first.as_text() and again.meta.llm_calls == 0
        assert est.pending_distills == 0 and est.pending_monologues == 2
    finally:
        TestProviderControl.reset()


# ---------------------------------------------------------------- 句中截断兜底（sentence-end-v1）
class ScriptedGateway(FakeGateway):
    """按脚本逐次返回文本；finish_reason 与真实提供方一样可能谎报 stop，适配器按句末自查。"""

    def __init__(self, outputs):
        super().__init__()
        self.outputs = list(outputs)
        self.requests = []

    async def call(self, purpose, messages, **kwargs):
        self.requests.append((purpose, messages, kwargs))
        return self.outputs[len(self.requests) - 1], None


def _segment():
    from fireside_memory import EventView, Segment

    return Segment(
        act_id="act_cut",
        sub_channel_id=None,
        events=(
            EventView(id="evt_1", act_id="act_cut", seq=1, kind="speech", speaker="张三", text="把钥匙放在桌上。"),
        ),
    )


def _profile():
    from fireside_memory import ProfileBlock

    return ProfileBlock(entity_id="ent_1", name="张三")


@pytest.mark.parametrize(
    "text,complete",
    [
        ("张三把碗推回半寸。", True),
        ("他说：「好。」", True),
        ("（收碗，起身。）", True),
        ("……", True),
        ("没人应声……", True),
        ("半路——", False),
        ("照旧去问，", False),
        ("我王五船牌、", False),
        ("回头对王五说刀他", False),
        ("", False),
        ("   ", False),
    ],
)
def test_text_is_complete_endings(text, complete):
    from fireside_memory.application.llm_adapters import text_is_complete

    assert text_is_complete(text) is complete


async def test_mid_sentence_distill_gets_one_complete_rewrite():
    from fireside_memory import GatewayDistiller, MemoryConfig

    gateway = ScriptedGateway(["回头对王五说刀他", "回头把刀插回王五刀鞘，按牢。"])
    result = await GatewayDistiller(gateway, MemoryConfig()).distill(_segment(), llm.CallContext(run_id="run_cut"))
    assert result == "回头把刀插回王五刀鞘，按牢。"
    assert len(gateway.requests) == 2
    first_system = gateway.requests[0][1][0].content
    second_system = gateway.requests[1][1][0].content
    assert "更简洁但完整" not in first_system and "更简洁但完整" in second_system
    assert gateway.requests[1][2]["max_tokens"] == gateway.requests[0][2]["max_tokens"]


@pytest.mark.parametrize("port", ["distill", "monologue", "compact"])
async def test_mid_sentence_rewrite_still_incomplete_is_rejected(port):
    from fireside_memory import GatewayCompactor, GatewayDistiller, GatewayMonologuer, MemoryConfig
    from fireside_kernel.errors import ErrorCode, ProviderError

    gateway = ScriptedGateway(["没写完", "还没完"])
    config = MemoryConfig()
    ctx = llm.CallContext(run_id="run_cut")
    with pytest.raises(ProviderError) as caught:
        if port == "distill":
            await GatewayDistiller(gateway, config).distill(_segment(), ctx)
        elif port == "monologue":
            await GatewayMonologuer(gateway, config).rewrite("完整的一句。", _profile(), ctx)
        else:
            await GatewayCompactor(gateway, config).compact(["完整的一句。"], _profile(), ctx)
    assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert len(gateway.requests) == 2


class NoModelGateway(FakeGateway):
    """网关一个可用模型都没有（例如 Agent 全走 SDK harness、没配钥匙）：解析与调用都报提供方不可用。"""

    def _unavailable(self):
        from fireside_kernel.errors import ErrorCode, ProviderError

        return ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "没有可用的文字服务")

    async def call(self, purpose, messages, **kw):
        self.calls.append((str(purpose), kw.get("ctx")))
        raise self._unavailable()

    async def embed(self, texts, *, ctx):
        raise self._unavailable()

    def resolve_model(self, purpose, ctx):
        raise self._unavailable()


@pytest.mark.parametrize("policy", ["fallback", "raise"])
async def test_no_model_at_all_follows_derived_failure_policy(story_factory, helpers, policy):
    from fireside_kernel.errors import ErrorCode, ProviderError
    from fireside_memory import (
        FALLBACK_MODEL_ID,
        Budget,
        GatewayCompactor,
        GatewayDistiller,
        GatewayEmbedder,
        GatewayMonologuer,
        GatewayTokenCounter,
        MemoryConfig,
    )

    s = await story_factory(["张三", "李四"])
    a1 = await s.open_act()
    await s.say(a1, "张三", "张三说：开门。")
    await s.commit(a1)
    a2 = await s.open_act()
    gw = NoModelGateway()
    cfg = MemoryConfig(derived_failure=policy)
    svc = await helpers.build_service(
        s.env,
        config=cfg,
        distiller=GatewayDistiller(gw, cfg),
        monologuer=GatewayMonologuer(gw, cfg),
        compactor=GatewayCompactor(gw, cfg),
        embedder=GatewayEmbedder(gw, cfg),
        token_counter=GatewayTokenCounter(gw),
    )
    with pytest.raises(ProviderError) as caught:
        GatewayEmbedder(gw, cfg).model_for(None)  # 嵌入不回退：检索自己会退回词法
    assert caught.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE

    run = svc.hydrate(s.seats["李四"], a2, None, Budget(model_id="codex:default", context_window=100000), None)
    if policy == "raise":
        with pytest.raises(ProviderError):
            await run
        return
    ctx = await run
    assert GatewayDistiller(gw, cfg).model_for(None) == FALLBACK_MODEL_ID
    assert [p for p, _ in gw.calls] == ["distill", "monologue"]  # 照常尝试，失败后回退
    assert ctx.memory_segments and "开门" in ctx.memory_segments[0].text  # 记忆退回段原文，不丢
