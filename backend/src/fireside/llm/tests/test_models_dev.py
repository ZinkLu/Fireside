"""models.dev enrichment of the explicit registry, cache handling and compatible providers."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from importlib import resources

import httpx
import pytest
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llmkit.models_dev import MODELS_DEV_URL, ModelsDevData, dump_document, parse_document, parse_providers

from fireside.llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside.llm.gateway import AdapterRegistry
from fireside.llm.models import models_dev
from fireside.llm.models.catalog import ModelCatalog
from fireside.llm.models.models_dev import SNAPSHOT_FILE, ModelsDevStore, bundled_snapshot, local_url
from fireside.llm.routing import Router, RoutingPolicy
from fireside.llm.secrets import InMemorySecretsStore
from fireside.models.llm import CallContext

LATER = datetime(2027, 1, 1, tzinfo=UTC)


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


def declared(*model_ids: str, providers: dict[str, ProviderConfig] | None = None) -> LlmConfig:
    inferred: dict[str, ProviderConfig] = {}
    entries: dict[str, ModelConfig] = {}
    for model_id in model_ids:
        provider, _, model = model_id.partition(":")
        if provider != "test":
            inferred[provider] = ProviderConfig(kind=provider)  # type: ignore[arg-type] - Tests use official IDs.
        entries[model_id] = ModelConfig(provider=provider, model=model)
    return LlmConfig(
        providers=providers if providers is not None else inferred,
        models=entries,
        slots=ModelDefaults(default=model_ids[0]) if model_ids else ModelDefaults(),
    )


def catalog(dev: ModelsDevData | None = None, *, config: LlmConfig | None = None, **kw) -> ModelCatalog:
    cat = ModelCatalog(config or LlmConfig(), adapter_for=kw.pop("adapter_for", lambda p: object()), **kw)
    if dev is not None:
        cat._apply_models_dev(dev)
    return cat


def keys(*providers: str):
    return lambda p: p in providers


def test_conversion_enriches_only_declared_models() -> None:
    config = declared("anthropic:claude-new-6", "anthropic:claude-sonnet-5-5", "openai:gpt-split")
    cat = catalog(data(), config=config, has_key=keys())
    spec = cat.require("anthropic:claude-new-6")
    assert (spec.price_in, spec.price_out) == (3_000_000, 15_000_000)
    assert (spec.context_window, spec.max_output_tokens) == (400_000, 64_000)
    assert spec.capabilities == {"tools", "json_schema", "vision", "streaming"}
    assert spec.info is not None and spec.info.name == "CLAUDE-NEW-6" and spec.info.knowledge == "2026-03"
    assert spec.info.source == "anthropic" and not spec.local
    sonnet = cat.require("anthropic:claude-sonnet-5-5")
    assert sonnet.info is not None and sonnet.info.price_cache_read == 150_000
    assert cat.require("openai:gpt-split").context_window == 272_000 + 64_000
    ids = {s.id for s in cat.specs()}
    assert ids == set(config.models)
    assert not ids & {
        "openai:gpt-image-9",
        "openai:rerank-1",
        "openai:text-embedding-9",
        "anthropic:broken",
        "deepseek:deepseek-flash",
    }


def test_document_round_trip() -> None:
    original = data()
    again = parse_document(json.loads(dump_document(original)), origin="cache")
    assert again.fetched_at == LATER and again.model_count == original.model_count
    assert again.providers["deepseek"].api == "https://api.deepseek.com"
    assert again.providers["openai"].models["gpt-split"] == original.providers["openai"].models["gpt-split"]


def test_bundled_snapshot_is_stored_in_the_document_format() -> None:
    text = (resources.files("fireside.llm.models") / SNAPSHOT_FILE).read_text(encoding="utf-8")
    assert dump_document(bundled_snapshot(), url=json.loads(text)["source"]) == text


def test_snapshot_refresh_keeps_the_text_models_of_snapshot_providers(tmp_path, monkeypatch) -> None:
    fetched = []

    def fetch_catalog(url: str, **kw: object):
        fetched.append(url)
        return parse_providers({**API, "unlisted": {"id": "unlisted", "models": {"x-1": dev_model("x-1")}}})

    monkeypatch.setattr(models_dev, "fetch_catalog", fetch_catalog)
    target = tmp_path / "models_dev.json"
    target.write_text("previous", encoding="utf-8")
    snap = models_dev.write_snapshot(target, now=LATER)
    assert fetched == [MODELS_DEV_URL] and (snap.origin, snap.fetched_at) == ("snapshot", LATER)
    assert sorted(snap.providers) == ["anthropic", "deepseek", "openai"]
    assert sorted(snap.providers["openai"].models) == ["gpt-split", "text-embedding-3-small", "text-embedding-9"]
    assert target.read_text(encoding="utf-8") == dump_document(snap) and list(tmp_path.iterdir()) == [target]


def test_bundled_snapshot_covers_the_documented_official_examples() -> None:
    snap = bundled_snapshot()
    assert snap.fetched_at is not None and snap.origin == "snapshot"
    for provider, model in (("anthropic", "claude-sonnet-5-5"), ("openai", "gpt-6.1-sol")):
        assert model in snap.providers[provider].models


def test_explicit_fields_override_metadata_without_auto_selection() -> None:
    config = declared("anthropic:claude-new-6", "anthropic:claude-sonnet-5-5", "openai:gpt-split")
    config.models["anthropic:claude-new-6"].price_in = 1
    config.models["openai:gpt-split"].tier = "cheap"
    cat = catalog(data(), config=config, has_key=keys())
    sonnet = cat.require("anthropic:claude-sonnet-5-5")
    assert sonnet.tier == "standard" and not sonnet.auto and sonnet.price_in == 1_500_000
    new = cat.require("anthropic:claude-new-6")
    assert new.price_in == 1 and new.price_out == 15_000_000 and not new.auto
    assert cat.require("openai:gpt-split").tier == "cheap" and not cat.require("openai:gpt-split").auto
    assert list(cat._specs) == list(config.models)


def test_router_never_auto_picks_a_model() -> None:
    config = declared("anthropic:claude-new-6", "openai:gpt-split")
    config.model = None
    config.slots.default = ""
    cat = catalog(data(), config=config, has_key=keys("anthropic", "openai"))
    router = Router(RoutingPolicy.from_config(config), cat)
    assert router.effective_defaults() == ModelDefaults()
    with pytest.raises(DomainError):
        router.resolve("gm_turn", CallContext())
    router.set_defaults(ModelDefaults(default="anthropic:claude-new-6"))
    assert router.resolve("gm_turn", CallContext()).id == "anthropic:claude-new-6"


def test_undeclared_and_external_models_are_not_synthesized() -> None:
    cat = catalog(has_key=keys("openai"))
    for model_id in ("openai:gpt-unlisted", "kimi:kimi-code/k3", "synth:gemini-3.8-flash"):
        with pytest.raises(DomainError) as caught:
            cat.require(model_id)
        assert caught.value.details["reason"] == "unknown_model"
        assert cat.get(model_id) is None


def models_dev_server(state: dict) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        state.setdefault("hits", []).append(str(req.url))
        if state.get("down"):
            raise httpx.ConnectError("refused", request=req)
        if state.get("garbage"):
            return httpx.Response(200, json={"anthropic": {"models": {}}})
        return httpx.Response(200, json=API)

    return httpx.MockTransport(handler)


async def test_refresh_writes_cache_and_next_start_enriches_the_same_declaration(tmp_path) -> None:
    state: dict = {}
    path = tmp_path / "cache" / "models-dev.json"
    store = ModelsDevStore(cache_path=path, transport=models_dev_server(state))
    config = declared("anthropic:claude-new-6")
    cat = catalog(config=config, has_key=keys(), clock=FrozenClock(LATER), models_dev=store)
    assert cat.models_dev_status().origin == "snapshot"
    assert cat.require("anthropic:claude-new-6").price_in != 3_000_000
    assert cat.get("anthropic:not-declared") is None
    status = await cat.refresh_models_dev()
    assert state["hits"] == [MODELS_DEV_URL]
    assert status.origin == "cache" and status.fetched_at == LATER and status.models == 1
    assert cat.require("anthropic:claude-new-6").price_in == 3_000_000
    assert cat.get("anthropic:claude-sonnet-5-5") is None
    assert path.is_file() and not path.with_suffix(".tmp").exists()
    fresh = catalog(
        config=config, has_key=keys(), models_dev=ModelsDevStore(cache_path=path, transport=models_dev_server(state))
    )
    await fresh.refresh_availability()
    assert fresh.models_dev_status().origin == "cache"
    assert fresh.require("anthropic:claude-new-6").price_in == 3_000_000
    assert len(state["hits"]) == 1


async def test_cache_older_than_snapshot_is_ignored(tmp_path) -> None:
    path = tmp_path / "models-dev.json"
    path.write_text(dump_document(data(at=datetime(2020, 1, 1, tzinfo=UTC))), encoding="utf-8")
    cat = catalog(has_key=keys(), models_dev=ModelsDevStore(cache_path=path))
    await cat.load_models_dev_cache()
    assert cat.models_dev_status().origin == "snapshot"
    path.write_text("{not json", encoding="utf-8")
    broken = catalog(has_key=keys(), models_dev=ModelsDevStore(cache_path=path))
    await broken.load_models_dev_cache()
    assert broken.models_dev_status().origin == "snapshot"


@pytest.mark.parametrize(("flag", "reason"), [("down", "unreachable"), ("garbage", "invalid_data")])
async def test_refresh_failure_keeps_catalog(tmp_path, flag: str, reason: str) -> None:
    path = tmp_path / "models-dev.json"
    store = ModelsDevStore(cache_path=path, transport=models_dev_server({flag: True}))
    cat = catalog(config=declared("anthropic:claude-new-6"), has_key=keys(), clock=FrozenClock(LATER), models_dev=store)
    before = cat.specs()
    with pytest.raises(DomainError) as ei:
        await cat.refresh_models_dev()
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and ei.value.details["reason"] == reason
    assert cat.specs() == before and cat.models_dev_status().origin == "snapshot" and not path.exists()


def compat_server() -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "not-registered"}]})

    return httpx.MockTransport(handler)


def compat_catalog(providers: dict[str, ProviderConfig], models: dict[str, ModelConfig]) -> ModelCatalog:
    cfg = LlmConfig(
        load_entry_points=False,
        providers=providers,
        models=models,
        slots=ModelDefaults(default=next(iter(models))),
    )
    registry = AdapterRegistry(cfg, InMemorySecretsStore(), transport=compat_server())
    return catalog(data(), config=cfg, adapter_for=registry, has_key=registry.has_key)


async def test_cloud_compatible_endpoint_gets_models_dev_prices_without_discovery() -> None:
    providers = {
        "ds": ProviderConfig(kind="openai_compatible", base_url="https://api.deepseek.com/v1"),
        "deepseek": ProviderConfig(kind="openai_compatible", base_url="http://127.0.0.1:8080/v1"),
    }
    models = {
        "ds:deepseek-flash": ModelConfig(provider="ds", model="deepseek-flash"),
        "ds:mystery-1": ModelConfig(provider="ds", model="mystery-1"),
        "deepseek:deepseek-flash": ModelConfig(provider="deepseek", model="deepseek-flash", context_window=8192),
    }
    cat = compat_catalog(providers, models)
    await cat.refresh_availability()
    cloud = cat.require("ds:deepseek-flash")
    assert (cloud.price_in, cloud.price_out) == (150_000, 600_000) and not cloud.local and not cloud.free
    assert cloud.tier == "standard" and cloud.context_window == 400_000 and "local" not in cloud.capabilities
    assert cloud.info is not None and cloud.info.source == "deepseek" and "tools" in cloud.capabilities
    unknown = cat.require("ds:mystery-1")
    assert not unknown.local and not unknown.free and not unknown.price_known and unknown.info is None
    local = cat.require("deepseek:deepseek-flash")
    assert local.local and local.price_in == 0 and local.info is None and local.context_window == 8192
    assert cat.get("ds:not-registered") is None


async def test_a_model_declares_tool_calling_over_models_dev() -> None:
    providers = {
        "ds": ProviderConfig(kind="openai_compatible", base_url="https://api.deepseek.com/v1"),
        "lan": ProviderConfig(kind="openai_compatible", base_url="http://127.0.0.1:8080/v1"),
        "box": ProviderConfig(kind="openai_compatible", base_url="http://127.0.0.1:9090/v1"),
    }
    models = {
        "ds:deepseek-flash": ModelConfig(provider="ds", model="deepseek-flash", tools=False),
        "lan:mystery-1": ModelConfig(provider="lan", model="mystery-1", tools=True),
        "box:mystery-1": ModelConfig(provider="box", model="mystery-1"),
    }
    cat = compat_catalog(providers, models)
    await cat.refresh_availability()
    assert "tools" not in cat.require("ds:deepseek-flash").capabilities
    assert "tools" in cat.require("lan:mystery-1").capabilities
    assert "tools" not in cat.require("box:mystery-1").capabilities


async def test_explicit_model_limits_win_and_refresh_rematches() -> None:
    cat = compat_catalog(
        {"ds": ProviderConfig(kind="openai_compatible", base_url="https://api.deepseek.com")},
        {"ds:deepseek-flash": ModelConfig(provider="ds", model="deepseek-flash", context_window=65_536)},
    )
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
        ("http://[2001:4860:4860::8888]:8000/v1", False),
        ("http://[fd00::12]:8000/v1", True),
        ("http://[fe80::1]:8000/v1", True),
    ],
)
def test_local_url(url: str, local: bool) -> None:
    assert local_url(url) is local


def test_stale_compatible_probe_failure_recovers_to_unverified() -> None:
    from datetime import timedelta

    from fireside.models.llm import Availability

    cat = catalog(adapter_for=lambda p: object(), has_key=keys(), clock=FrozenClock(LATER), ttl_s=60)
    provider = "openai_compatible:ds"
    cat.set_availability(
        provider, Availability(ok=False, detail="unreachable", checked_at=LATER - timedelta(seconds=61))
    )
    av = cat.provider_availability(provider)
    assert av.ok and av.detail == "unverified"
    cat.set_availability(
        provider, Availability(ok=False, detail="unreachable", checked_at=LATER - timedelta(seconds=5))
    )
    assert not cat.provider_availability(provider).ok
