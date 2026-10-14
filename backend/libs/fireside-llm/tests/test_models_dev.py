"""02-llm.md §4.2：models.dev 资料进目录——换算、分层、自动挑选范围、手动更新与缓存、兼容服务匹配。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import InMemorySecretsStore, LlmConfig, ModelDefaults
from fireside_llm.config import CompatibleEndpoint, ModelOverride, ProvidersConfig
from fireside_llm.gateway import AdapterRegistry
from fireside_llm.models.catalog import ModelCatalog, builtin_catalog
from fireside_llm.models.models_dev import (
    MODELS_DEV_URL,
    ModelsDevData,
    ModelsDevStore,
    bundled_snapshot,
    dump_document,
    local_url,
    parse_document,
    parse_providers,
)
from fireside_llm.routing import Router, RoutingPolicy
from fireside_llm.types import CallContext

LATER = datetime(2027, 1, 1, tzinfo=UTC)  # 晚于随包快照


def dev_model(mid: str, **kw: object) -> dict[str, object]:
    return {
        "id": mid,
        "name": kw.pop("name", mid.upper()),
        "tool_call": True,
        "structured_output": True,
        "reasoning": False,
        "release_date": "2026-09-01",
        "knowledge": "2026-03",
        "modalities": {"input": ["text", "image"], "output": ["text"]},
        "limit": {"context": 400_000, "output": 64_000},
        "cost": {"input": 1.5, "output": 7.5, "cache_read": 0.15},
        **kw,
    }


API = {
    "anthropic": {
        "id": "anthropic",
        "name": "Anthropic",
        "models": {
            "claude-sonnet-5-5": dev_model("claude-sonnet-5-5"),
            "claude-new-6": dev_model("claude-new-6", cost={"input": 3, "output": 15}),
            "broken": {"id": "broken", "limit": "not-an-object"},
        },
    },
    "openai": {
        "id": "openai",
        "models": {
            "gpt-image-9": dev_model("gpt-image-9", modalities={"input": ["text"], "output": ["image"]}),
            "text-embedding-3-small": dev_model(
                "text-embedding-3-small", family="text-embedding", tool_call=False, cost={"input": 0.02}
            ),
            "text-embedding-9": dev_model(
                "text-embedding-9", family="text-embedding", tool_call=False, cost={"input": 0.02}
            ),
            "rerank-1": dev_model("rerank-1", type="reranking"),
            "gpt-split": dev_model("gpt-split", limit={"context": 400_000, "input": 272_000, "output": 64_000}),
        },
    },
    "deepseek": {
        "id": "deepseek",
        "api": "https://api.deepseek.com",
        "models": {"deepseek-flash": dev_model("deepseek-flash", cost={"input": 0.15, "output": 0.6})},
    },
    "not-a-provider": "x",
}


def data(**kw: object) -> ModelsDevData:
    return ModelsDevData(providers=parse_providers(API), fetched_at=kw.pop("at", LATER), origin="cache")


def catalog(dev: ModelsDevData | None = None, **kw) -> ModelCatalog:
    cat = ModelCatalog(kw.pop("overrides", None), adapter_for=kw.pop("adapter_for", lambda p: object()), **kw)
    if dev is not None:
        cat._apply_models_dev(dev)
    return cat


def keys(*providers: str):
    return lambda p: p in providers


# ------------------------------------------------------------ 换算
def test_conversion_prices_limits_and_capabilities() -> None:
    cat = catalog(data(), has_key=keys())
    spec = cat.require("anthropic:claude-new-6")
    assert (spec.price_in, spec.price_out) == (3_000_000, 15_000_000)  # USD / 1M → 微单位
    assert (spec.context_window, spec.max_output_tokens) == (400_000, 64_000)
    assert spec.capabilities == {"tools", "json_schema", "vision", "streaming"}
    assert spec.info is not None and spec.info.name == "CLAUDE-NEW-6" and spec.info.knowledge == "2026-03"
    assert spec.info.source == "anthropic" and not spec.local
    sonnet = cat.require("anthropic:claude-sonnet-5-5")
    assert sonnet.info is not None and sonnet.info.price_cache_read == 150_000
    # 有单独输入上限：窗口不超过 输入 + 输出
    assert cat.require("openai:gpt-split").context_window == 272_000 + 64_000
    embed = cat.require("openai:text-embedding-9")
    assert embed.capabilities == {"embeddings"} and embed.max_output_tokens == 0
    assert (embed.price_in, embed.price_out) == (20_000, 0)
    # 只产出图片的、重排的、坏条目不进文字目录
    ids = {s.id for s in cat.specs()}
    assert not ids & {"openai:gpt-image-9", "openai:rerank-1", "anthropic:broken"}
    # 兼容服务的提供方不直接进目录（等发现时匹配）
    assert not any(s.id.startswith("deepseek") for s in cat.specs())


def test_document_round_trip() -> None:
    original = data()
    again = parse_document(json.loads(dump_document(original)), origin="cache")
    assert again.fetched_at == LATER and again.model_count == original.model_count
    assert again.providers["deepseek"].api == "https://api.deepseek.com"
    assert again.providers["openai"].models["gpt-split"] == original.providers["openai"].models["gpt-split"]


def test_bundled_snapshot_backs_every_curated_entry() -> None:
    snap = bundled_snapshot()
    assert snap.fetched_at is not None and snap.origin == "snapshot"
    _, curated = builtin_catalog()
    for entry in curated:
        if entry.provider == "test":
            continue
        provider, _, name = entry.id.partition(":")
        assert name in snap.providers[provider].models, f"{entry.id} 不在 models.dev 快照里"


# ------------------------------------------------------------ 分层与自动挑选
def test_layers_curated_tier_then_config_override() -> None:
    overrides = {
        "anthropic:claude-new-6": ModelOverride(price_in=1),
        "openai:gpt-split": ModelOverride(tier="cheap"),
    }
    cat = catalog(data(), has_key=keys(), overrides=overrides)
    sonnet = cat.require("anthropic:claude-sonnet-5-5")
    assert (
        sonnet.tier == "standard" and sonnet.auto and sonnet.price_in == 1_500_000
    )  # 档位来自精选，事实来自 models.dev
    new = cat.require("anthropic:claude-new-6")
    assert new.price_in == 1 and new.price_out == 15_000_000 and not new.auto  # 配置只改给出的字段
    assert cat.require("openai:gpt-split").auto  # 配置给了档位 → 参与自动挑选
    # 精选条目在前；models.dev 里没有的精选条目用 catalog.json 兜底
    order = [s.id for s in cat.specs()]
    assert order[0] == "anthropic:claude-opus-5-5" and order.index("anthropic:claude-new-6") > order.index("test:embed")
    fallback = cat.require("anthropic:claude-opus-5-5")
    assert fallback.auto and fallback.tier == "strong" and fallback.price_in is None and fallback.info is None


def test_auto_pick_only_considers_curated_models() -> None:
    cat = catalog(data(), has_key=keys("anthropic", "openai"))
    router = Router(RoutingPolicy(), cat)
    effective = router.effective_defaults()
    assert effective.default == "anthropic:claude-sonnet-5-5"
    assert effective.embed == "openai:text-embedding-3-small"  # 不会挑到 models.dev 补齐的 text-embedding-9
    # 补齐的模型点名就能用
    router.set_defaults(ModelDefaults(default="anthropic:claude-new-6"))
    assert router.resolve("narrator", CallContext()).id == "anthropic:claude-new-6"
    # 只有补齐模型的提供方有钥匙：自动挑不出来，不会随手挑一个
    only = catalog(data(), has_key=keys("anthropic"))
    only._specs = {k: v for k, v in only._specs.items() if not (v.auto and v.provider == "anthropic")}
    assert Router(RoutingPolicy(), only).effective_defaults().default == ""


def test_ad_hoc_model_is_not_auto_picked() -> None:
    cat = catalog(has_key=keys("openai"))
    spec = cat.require("openai:gpt-unlisted")
    assert not spec.auto and spec.price_in is None


def test_external_namespace_ids_are_known_but_not_callable() -> None:
    """外部 harness 自己解析的模型 id（kimi:… / opencode:…）：能填、窗口按 harness 登记，网关照旧调不了。"""
    from fireside_kernel.errors import DomainError, ErrorCode

    cat = catalog(has_key=keys("openai"))
    with pytest.raises(DomainError):
        cat.require("kimi:kimi-code/k3")  # 没登记命名空间之前认不出
    cat.allow_external("kimi", context_window=262_144)
    spec = cat.require("kimi:kimi-code/k3")
    assert (spec.provider, spec.context_window, spec.auto, spec.price_known) == ("kimi", 262_144, False, False)
    assert cat.get("kimi:kimi-code/k3") is spec and not cat.availability(spec).ok
    with pytest.raises(DomainError) as exc:  # 报价 / 网关调用：不可用，而不是「认不出」
        Router(RoutingPolicy(), cat).resolve("actor_turn", CallContext(model_override="kimi:kimi-code/k3"))
    assert exc.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE


def test_external_namespace_with_models_dev_source_is_priced():
    """登记了 models.dev 来源的命名空间（Antigravity 的 google:）：快照认得的模型带价格与窗口，认不得的照旧未知。"""
    cat = catalog(has_key=keys())
    cat.allow_external("google", context_window=1_048_576, source="google")
    spec = cat.require("google:gemini-3.8-flash")  # 随包快照收录了 google
    assert (spec.provider, spec.auto, spec.price_known) == ("google", False, True)
    assert spec.info is not None and spec.info.source == "google" and spec.info.price_cache_read is not None
    assert spec.context_window > 0 and not cat.availability(spec).ok  # 网关仍调不了
    unknown = cat.require("google:gemini-unknown")
    assert (unknown.price_known, unknown.context_window) == (False, 1_048_576)


# ------------------------------------------------------------ 手动更新与缓存
def models_dev_server(state: dict) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        state.setdefault("hits", []).append(str(req.url))
        if state.get("down"):
            raise httpx.ConnectError("refused", request=req)
        if state.get("garbage"):
            return httpx.Response(200, json={"anthropic": {"models": {}}})
        return httpx.Response(200, json=API)

    return httpx.MockTransport(handler)


async def test_refresh_writes_cache_and_next_start_uses_it(tmp_path) -> None:
    state: dict = {}
    path = tmp_path / "cache" / "models-dev.json"
    store = ModelsDevStore(cache_path=path, transport=models_dev_server(state))
    cat = catalog(has_key=keys(), clock=FrozenClock(LATER), models_dev=store)
    assert cat.models_dev_status().origin == "snapshot" and cat.get("anthropic:claude-new-6") is None
    status = await cat.refresh_models_dev()
    assert state["hits"] == [MODELS_DEV_URL]
    assert status.origin == "cache" and status.fetched_at == LATER and status.models == len(cat.specs())
    assert cat.require("anthropic:claude-new-6").price_in == 3_000_000
    assert path.is_file() and not path.with_suffix(".tmp").exists()
    # 下次启动：读缓存，不联网
    fresh = catalog(has_key=keys(), models_dev=ModelsDevStore(cache_path=path, transport=models_dev_server(state)))
    await fresh.refresh_availability()
    assert fresh.models_dev_status().origin == "cache" and fresh.get("anthropic:claude-new-6") is not None
    assert len(state["hits"]) == 1


async def test_cache_older_than_snapshot_is_ignored(tmp_path) -> None:
    path = tmp_path / "models-dev.json"
    path.write_text(dump_document(data(at=datetime(2020, 1, 1, tzinfo=UTC))), encoding="utf-8")
    cat = catalog(has_key=keys(), models_dev=ModelsDevStore(cache_path=path))
    await cat.load_models_dev_cache()
    assert cat.models_dev_status().origin == "snapshot"
    path.write_text("{not json", encoding="utf-8")  # 坏文件也只是回到快照
    broken = catalog(has_key=keys(), models_dev=ModelsDevStore(cache_path=path))
    await broken.load_models_dev_cache()
    assert broken.models_dev_status().origin == "snapshot"


@pytest.mark.parametrize(("flag", "reason"), [("down", "unreachable"), ("garbage", "invalid_data")])
async def test_refresh_failure_keeps_catalog(tmp_path, flag: str, reason: str) -> None:
    path = tmp_path / "models-dev.json"
    store = ModelsDevStore(cache_path=path, transport=models_dev_server({flag: True}))
    cat = catalog(has_key=keys(), clock=FrozenClock(LATER), models_dev=store)
    before = cat.specs()
    with pytest.raises(DomainError) as ei:
        await cat.refresh_models_dev()
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and ei.value.details["reason"] == reason
    assert cat.specs() == before and cat.models_dev_status().origin == "snapshot" and not path.exists()


# ------------------------------------------------------------ OpenAI 兼容服务
def compat_server() -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}, {"id": "mystery-1"}]})

    return httpx.MockTransport(handler)


def compat_catalog(*endpoints: CompatibleEndpoint) -> ModelCatalog:
    cfg = LlmConfig(load_entry_points=False, providers=ProvidersConfig(compatible=list(endpoints)))
    registry = AdapterRegistry(cfg, InMemorySecretsStore(), transport=compat_server())
    return catalog(data(), adapter_for=registry, has_key=registry.has_key)


async def test_cloud_compatible_endpoint_gets_models_dev_prices() -> None:
    cat = compat_catalog(
        CompatibleEndpoint(name="ds", base_url="https://api.deepseek.com/v1"),
        CompatibleEndpoint(name="deepseek", base_url="http://127.0.0.1:8080/v1", context_window=8192),
    )
    await cat.refresh_availability()
    cloud = cat.require("ds:deepseek-flash")  # 同主机匹配，名字不必一样
    assert (cloud.price_in, cloud.price_out) == (150_000, 600_000) and not cloud.local and not cloud.free
    assert cloud.tier == "standard" and cloud.context_window == 400_000 and "local" not in cloud.capabilities
    assert cloud.info is not None and cloud.info.source == "deepseek"
    assert "tools" not in cloud.capabilities  # 输出模式仍按服务配置
    unknown = cat.require("ds:mystery-1")  # models.dev 不认识的：照旧
    assert unknown.local and unknown.info is None
    local = cat.require("deepseek:deepseek-flash")  # 本机地址：本地免费，哪怕名字对得上
    assert local.local and local.price_in == 0 and local.info is None


async def test_explicit_endpoint_limits_win_and_refresh_rematches() -> None:
    cat = compat_catalog(CompatibleEndpoint(name="ds", base_url="https://api.deepseek.com", context_window=65_536))
    await cat.refresh_availability()
    assert cat.require("ds:deepseek-flash").context_window == 65_536
    cheaper = json.loads(json.dumps(API))
    cheaper["deepseek"]["models"]["deepseek-flash"]["cost"] = {"input": 0.1, "output": 0.2}
    cat._apply_models_dev(ModelsDevData(providers=parse_providers(cheaper), fetched_at=LATER, origin="cache"))
    assert cat.require("ds:deepseek-flash").price_out == 200_000


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://localhost:11434/v1", True),
        ("http://127.0.0.1:1234/v1", True),
        ("http://192.168.1.20:8000/v1", True),
        ("http://[::1]:8000/v1", True),
        ("http://gpu-box:8000/v1", True),
        ("http://studio.local/v1", True),
        ("https://api.deepseek.com", False),
        ("https://8.8.8.8/v1", False),
    ],
)
def test_local_url(url: str, local: bool) -> None:
    assert local_url(url) is local
