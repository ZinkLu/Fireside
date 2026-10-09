"""Truncated text cannot become a reusable memory artifact; old versions are bypassed."""

from __future__ import annotations

import json

import httpx
import pytest
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_llm import CallContext, InMemorySecretsStore, LlmConfig, UsageQuery, build_gateway
from fireside_memory import Budget, GatewayCompactor, GatewayDistiller, GatewayMonologuer, MemoryConfig
from fireside_store.entities.caches import DistillCacheEntity, MonologueCacheEntity
from fireside_store.orm.session import close_current_session, get_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_store.testing import make_env
from sqlalchemy import select

SHORT = "张三把酒碗往桌心推回半"
FULL = "张三把酒碗往桌心推回半寸。"
MONO = "我看见张三把酒碗往桌心推回半寸。"
LONG = "张三把酒碗推回桌心。" * 120
BIG = Budget(model_id="deepseek:deepseek-flash", context_window=65536, reserve_for_output=0)
SMALL = Budget(model_id="deepseek:deepseek-flash", context_window=300, reserve_for_output=0, near_segments=0)


@pytest.fixture
async def env(tmp_path):
    """Own the read session as well as the database when exercising failed hydration."""
    result = await make_env(tmp_path)
    try:
        yield result
    finally:
        await close_current_session()
        await result.db.dispose()


@pytest.fixture
async def memory_gateway(env):
    gateways = []

    def make(responses):
        requests = []

        def handle(request):
            assert request.method == "POST" and str(request.url) == "https://api.deepseek.com/beta/chat/completions"
            requests.append(json.loads(request.content))
            assert len(requests) <= len(responses), "unexpected extra request"
            content, reason = responses[len(requests) - 1]
            return httpx.Response(
                200,
                json={
                    "id": "mock-completion",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "deepseek-flash",
                    "choices": [
                        {"index": 0, "finish_reason": reason, "message": {"role": "assistant", "content": content}}
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 600, "total_tokens": 700},
                },
            )

        config = LlmConfig.model_validate(
            {
                "model": "deepseek:deepseek-flash",
                "load_entry_points": False,
                "retry": {"max_retries": 0},
                "providers": {
                    "compatible": [
                        {
                            "name": "deepseek",
                            "base_url": "https://api.deepseek.com/beta",
                            "discover": False,
                            "models": ["deepseek-flash"],
                            "context_window": 65536,
                        }
                    ]
                },
                "models": {
                    "deepseek:deepseek-flash": {
                        "provider": "openai_compatible:deepseek",
                        "model_name": "deepseek-flash",
                        "capabilities": ["tools"],
                        "context_window": 65536,
                    }
                },
            }
        )
        gateway = build_gateway(
            config,
            repos=env.repos,
            transaction=transaction_scope,
            clock=env.clock,
            secrets=InMemorySecretsStore({"deepseek": "dummy-test-key"}),
            transport=httpx.MockTransport(handle),
        )
        gateways.append(gateway)
        return gateway, requests

    yield make
    for gateway in gateways:
        gateway.close()


async def service(story, gateway, helpers, *, legacy=False):
    config = MemoryConfig(prewarm=False, retrieval="lexical", prompt_version="custom-revision")
    ports = [port(gateway, config) for port in (GatewayDistiller, GatewayMonologuer, GatewayCompactor)]
    if legacy:
        for port in ports:
            port.prompt_version = f"{config.prompt_version}:event-semantics-v2"  # Already persisted old keys.
    else:
        assert (
            ports[0].prompt_version
            == "custom-revision:event-semantics-v2:complete-text-v1:sentence-end-v1:distill-budget-v1:max600"
        )
        assert [port.prompt_version for port in ports[1:]] == [
            "custom-revision:event-semantics-v2:complete-text-v1:sentence-end-v1:monologue-budget-v1:max600",
            "custom-revision:event-semantics-v2:complete-text-v1:sentence-end-v1:compact-budget-v1:max800",
        ]
    return await helpers.build_service(
        story.env,
        config=config,
        distiller=ports[0],
        monologuer=ports[1],
        compactor=ports[2],
        token_counter=helpers.CharCounter(),
    )


async def scenario(story_factory, *, current=False):
    story = await story_factory(["张三", "李四"])
    first = await story.open_act()
    await story.say(first, "张三", LONG if current else FULL, kind="action")
    if current:
        await story.say(first, "李四", "我看见了。")
        act = first
    else:
        await story.commit(first)
        act = await story.open_act()
    attribution = CallContext(
        channel_id=story.channel_id, act_id=act, seat_id=story.seats["李四"], run_id="run_truncation"
    )
    return story, act, attribution


async def hydrate(svc, story, act, attribution, budget=BIG):
    return await svc.hydrate(story.seats["李四"], act, None, budget, attribution)


async def cache_and_ledger(env):
    async with env.read() as repos:
        session = get_current_session()
        rows = []
        for entity in (DistillCacheEntity, MonologueCacheEntity):
            rows.extend((await session.execute(select(entity.cache_key, entity.text))).all())
        ledger = await repos.usage.list(UsageQuery(run_id="run_truncation"), limit=100)
    return dict(rows), ledger


async def test_repaired_distill_only_is_cached_and_then_reused(story_factory, helpers, memory_gateway):
    story, act, attribution = await scenario(story_factory)
    gateway, requests = memory_gateway([(SHORT, "length"), (FULL, "stop"), (MONO, "stop")])
    svc = await service(story, gateway, helpers)
    first = await hydrate(svc, story, act, attribution)
    second = await hydrate(svc, story, act, attribution)
    assert first.memory_segments[0].distilled == FULL and first.memory_segments[0].text == MONO
    assert second.as_text() == first.as_text() and second.meta.llm_calls == 0
    assert len(requests) == 3 and [r["max_tokens"] for r in requests] == [600, 600, 600]
    cache, ledger = await cache_and_ledger(story.env)
    assert set(cache.values()) == {FULL, MONO} and SHORT not in cache.values()
    assert sorted((str(row.purpose), row.outcome, row.tokens_out) for row in ledger) == [
        ("distill", "repaired", 1200),
        ("monologue", "ok", 600),
    ]


@pytest.mark.parametrize("stage", ["distill", "monologue", "historical_compact", "current_compact"])
async def test_repeated_length_keeps_failed_ledger_without_failed_cache(story_factory, helpers, memory_gateway, stage):
    story, act, attribution = await scenario(story_factory, current=stage == "current_compact")
    prefix = {
        "distill": [],
        "monologue": [(FULL, "stop")],
        "historical_compact": [(LONG, "stop"), (LONG, "stop")],
        "current_compact": [],
    }[stage]
    gateway, requests = memory_gateway([*prefix, (SHORT, "length"), (SHORT, "length")])
    svc = await service(story, gateway, helpers)
    budget = SMALL if "compact" in stage else BIG
    with pytest.raises(ProviderError) as caught:
        await hydrate(svc, story, act, attribution, budget)
    assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert len(requests) == len(prefix) + 2
    expected_limit = 800 if "compact" in stage else 600
    assert [request["max_tokens"] for request in requests[-2:]] == [expected_limit, expected_limit]
    cache, ledger = await cache_and_ledger(story.env)
    assert SHORT not in cache.values() and all(not key.startswith("compact|") for key in cache)
    assert len(cache) == len(prefix)  # Earlier successful items survive; the failed artifact never gets a key.
    if stage == "monologue":
        assert all(not key.startswith("monologue|") for key in cache) and list(cache.values()) == [FULL]
    assert len(ledger) == len(prefix) + 1
    failed = [row for row in ledger if row.outcome == "failed"]
    assert len(failed) == 1 and (failed[0].tokens_in, failed[0].tokens_out) == (200, 1200)
    assert str(failed[0].purpose) == ("monologue" if stage == "monologue" else "distill")


async def test_truncated_derived_text_falls_back_to_verbatim_when_configured(story_factory, helpers, memory_gateway):
    story, act, attribution = await scenario(story_factory)
    gateway, requests = memory_gateway([(SHORT, "length"), (SHORT, "length"), (MONO, "stop")])
    config = MemoryConfig(
        prewarm=False, retrieval="lexical", prompt_version="custom-revision", derived_failure="fallback"
    )
    svc = await helpers.build_service(
        story.env,
        config=config,
        distiller=GatewayDistiller(gateway, config),
        monologuer=GatewayMonologuer(gateway, config),
        compactor=GatewayCompactor(gateway, config),
        token_counter=helpers.CharCounter(),
    )
    out = await hydrate(svc, story, act, attribution)
    seg = out.memory_segments[0]
    assert seg.distilled == f"#1 [动作·公开] 张三：{FULL}"  # 蒸馏回退到段原文（逐字转录），不收截断文本
    assert seg.text == MONO
    cache, ledger = await cache_and_ledger(story.env)
    assert set(cache.values()) == {seg.distilled, MONO}
    assert [row.outcome for row in ledger if str(row.purpose) == "distill"] == ["failed"]


@pytest.mark.parametrize("current", [False, True], ids=["historical_compact", "current_compact"])
async def test_custom_version_bypasses_previous_text_caches_once(story_factory, helpers, memory_gateway, current):
    story, act, attribution = await scenario(story_factory, current=current)
    # Identical successful inputs ensure compact's content hash alone cannot distinguish these versions.
    prefix = [] if current else [(LONG, "stop"), (LONG, "stop")]
    old_gateway, old_requests = memory_gateway([*prefix, ("旧压缩缓存。", "stop")])
    old = await hydrate(await service(story, old_gateway, helpers, legacy=True), story, act, attribution, SMALL)
    old_cache, _ = await cache_and_ledger(story.env)
    assert "旧压缩缓存。" in old.as_text()
    assert len(old_requests) == len(prefix) + 1
    assert all("custom-revision:event-semantics-v2" in key and "complete-text-v1" not in key for key in old_cache)
    assert any(key.startswith("compact|") for key in old_cache)
    if not current:
        assert any(key.startswith("distill|") for key in old_cache)
        assert any(key.startswith("monologue|") for key in old_cache)

    gateway, requests = memory_gateway([*prefix, ("新压缩缓存。", "stop")])
    svc = await service(story, gateway, helpers)
    fresh = await hydrate(svc, story, act, attribution, SMALL)
    assert len(requests) == len(prefix) + 1 and "新压缩缓存。" in fresh.as_text()
    assert "旧压缩缓存。" not in fresh.as_text()
    again = await hydrate(svc, story, act, attribution, SMALL)
    assert again.as_text() == fresh.as_text() and again.meta.llm_calls == 0
    assert len(requests) == len(prefix) + 1
    cache, _ = await cache_and_ledger(story.env)
    assert all(cache[key] == value for key, value in old_cache.items())  # Non-destructive invalidation.
    assert len(cache) == 2 * len(old_cache)
    assert all("complete-text-v1" in key for key in cache.keys() - old_cache.keys())


@pytest.mark.parametrize("previous", ["complete-text", "different-budget"])
async def test_distill_prompt_upgrade_refreshes_dependent_monologue_once(
    story_factory, helpers, memory_gateway, previous
):
    story, act, attribution = await scenario(story_factory)

    async def build(gateway, *, old):
        config = MemoryConfig(
            prewarm=False,
            prompt_version="custom-revision",
            distill_max_tokens=300 if old and previous == "different-budget" else 600,
        )
        distiller = GatewayDistiller(gateway, config)
        monologuer, compactor = GatewayMonologuer(gateway, config), GatewayCompactor(gateway, config)
        if old and previous == "complete-text":
            distiller.prompt_version = "custom-revision:event-semantics-v2:complete-text-v1"
        assert monologuer.prompt_version.endswith(":monologue-budget-v1:max600")
        assert compactor.prompt_version.endswith(":compact-budget-v1:max800")
        return await helpers.build_service(
            story.env,
            config=config,
            distiller=distiller,
            monologuer=monologuer,
            compactor=compactor,
            token_counter=helpers.CharCounter(),
        )

    old_gateway, old_requests = memory_gateway([(FULL, "stop"), ("旧独白缓存。", "stop")])
    old = await hydrate(await build(old_gateway, old=True), story, act, attribution)
    old_cache, _ = await cache_and_ledger(story.env)
    assert old.meta.llm_calls == len(old_requests) == len(old_cache) == 2
    assert "旧独白缓存。" in old.as_text()

    # Keep the distilled text identical: the monologue refresh must follow the distill key, not a text difference.
    gateway, requests = memory_gateway([(FULL, "stop"), ("新独白缓存。", "stop")])
    upgraded = await build(gateway, old=False)
    fresh = await hydrate(upgraded, story, act, attribution)
    assert fresh.meta.llm_calls == len(requests) == 2
    assert fresh.memory_segments[0].distilled == old.memory_segments[0].distilled == FULL
    assert "新独白缓存。" in fresh.as_text() and "旧独白缓存。" not in fresh.as_text()
    assert requests[1]["messages"][-1]["content"] == FULL
    again = await hydrate(upgraded, story, act, attribution)
    assert again.as_text() == fresh.as_text() and again.meta.llm_calls == 0 and len(requests) == 2

    cache, ledger = await cache_and_ledger(story.env)
    assert len(cache) == 4 and all(cache[key] == text for key, text in old_cache.items())
    new_keys = cache.keys() - old_cache.keys()
    assert {key.split("|", 1)[0] for key in new_keys} == {"distill", "monologue"}
    assert all("distill-budget-v1:max600" in key for key in new_keys)
    assert sorted(str(row.purpose) for row in ledger) == ["distill", "distill", "monologue", "monologue"]


@pytest.mark.parametrize("previous", ["without-budget-key", "different-budget"])
@pytest.mark.parametrize("stage", ["monologue", "historical_compact", "current_compact"])
async def test_output_budget_change_refreshes_only_affected_memory(
    story_factory, helpers, memory_gateway, stage, previous
):
    """Changing a rewrite/compact allowance must not keep a shorter cached result."""
    try:
        await _check_output_budget_change(story_factory, helpers, memory_gateway, stage, previous)
    finally:
        await close_current_session()


async def _check_output_budget_change(story_factory, helpers, memory_gateway, stage, previous):
    story, act, attribution = await scenario(story_factory, current=stage == "current_compact")
    prefix = {
        "monologue": [(FULL, "stop")],
        "historical_compact": [(LONG, "stop"), (LONG, "stop")],
        "current_compact": [],
    }[stage]
    budget = BIG if stage == "monologue" else SMALL

    async def build(gateway, *, old):
        config = MemoryConfig(
            prewarm=False,
            prompt_version="custom-revision",
            monologue_max_tokens=300 if old and previous == "different-budget" and stage == "monologue" else 600,
            compact_max_tokens=400 if old and previous == "different-budget" and stage != "monologue" else 800,
        )
        distiller, monologuer, compactor = [
            port(gateway, config) for port in (GatewayDistiller, GatewayMonologuer, GatewayCompactor)
        ]
        if old and previous == "without-budget-key":
            affected = monologuer if stage == "monologue" else compactor
            affected.prompt_version = "custom-revision:event-semantics-v2:complete-text-v1"
        return await helpers.build_service(
            story.env,
            config=config,
            distiller=distiller,
            monologuer=monologuer,
            compactor=compactor,
            token_counter=helpers.CharCounter(),
        )

    old_gateway, old_requests = memory_gateway([*prefix, ("旧记忆。", "stop")])
    old = await hydrate(await build(old_gateway, old=True), story, act, attribution, budget)
    old_cache, _ = await cache_and_ledger(story.env)
    assert "旧记忆。" in old.as_text() and len(old_requests) == len(prefix) + 1
    expected_limit = 600 if stage == "monologue" else 800
    old_limit = expected_limit // 2 if previous == "different-budget" else expected_limit
    assert old_requests[-1]["max_tokens"] == old_limit

    gateway, requests = memory_gateway([("新记忆。", "stop")])
    service = await build(gateway, old=False)
    fresh = await hydrate(service, story, act, attribution, budget)
    assert fresh.meta.llm_calls == len(requests) == 1
    assert requests[0]["max_tokens"] == expected_limit
    assert "新记忆。" in fresh.as_text() and "旧记忆。" not in fresh.as_text()
    again = await hydrate(service, story, act, attribution, budget)
    assert again.as_text() == fresh.as_text() and again.meta.llm_calls == 0 and len(requests) == 1
    cache, ledger = await cache_and_ledger(story.env)
    assert len(cache) == len(old_cache) + 1
    assert all(cache[key] == text for key, text in old_cache.items())
    assert {key.split("|", 1)[0] for key in cache.keys() - old_cache.keys()} == {
        "monologue" if stage == "monologue" else "compact"
    }
    assert len(ledger) == len(prefix) + 2 and all(row.outcome == "ok" for row in ledger)
