"""The models.dev catalog: parsing, the snapshot document, fetching and model classification, all offline."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from fireside_llmkit.errors import ProviderRejected, ProviderTransient
from fireside_llmkit.models_dev import (
    MODELS_DEV_URL,
    SOURCE_NAME,
    DevModel,
    ModelsDevData,
    dump_document,
    embedding_model,
    fetch_catalog,
    parse_document,
    parse_providers,
    read_document,
    text_model,
    write_document,
)

FETCHED = datetime(2026, 11, 1, 12, 30, tzinfo=UTC)
MIRROR = "https://mirror.acme.example/api.json"

CATALOG = {
    "zeta": {
        "id": "zeta",
        "name": "Zeta",
        "api": "https://api.zeta.example/v1",
        "env": ["ZETA_API_KEY"],
        "models": {
            "z-chat": {
                "id": "z-chat",
                "name": "Z Chat",
                "tool_call": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "limit": {"context": 64000, "output": 8000},
                "cost": {"input": 0.5, "output": 1.5, "cache_read": 0.05},
            },
            "z-embed": {"id": "z-embed", "type": "embedding", "cost": {"input": 0.02}},
        },
    },
    "alpha": {
        "id": "alpha",
        "name": "Alpha",
        "doc": "https://alpha.example/docs",
        "models": {"a-1": {"id": "a-1", "reasoning": True, "release_date": "2026-09-01", "experimental": {"x": 1}}},
    },
}


def catalog() -> ModelsDevData:
    return ModelsDevData(providers=parse_providers(CATALOG), fetched_at=FETCHED, origin="cache")


def test_providers_and_models_are_read_and_unknown_fields_ignored():
    providers = parse_providers(CATALOG)
    assert sorted(providers) == ["alpha", "zeta"]
    zeta = providers["zeta"]
    assert (zeta.name, zeta.api, zeta.doc) == ("Zeta", "https://api.zeta.example/v1", None)
    chat = zeta.models["z-chat"]
    assert chat.cost is not None and chat.cost.cache_read == 0.05
    assert chat.limit is not None and (chat.limit.context, chat.limit.output) == (64000, 8000)
    assert chat.modalities is not None and chat.modalities.input == ("text", "image")
    assert providers["alpha"].models["a-1"].reasoning is True


def test_malformed_entries_are_skipped():
    raw = {
        **CATALOG,
        "not-a-provider": ["x"],
        "no-models": {"name": "Empty", "models": "none"},
        "partial": {"models": {"ok": {"id": "ok"}, "no-id": {"name": "No id"}, "bad-limit": {"id": "b", "limit": 5}}},
    }
    providers = parse_providers(raw)
    assert sorted(providers) == ["alpha", "no-models", "partial", "zeta"]
    assert providers["no-models"].models == {}
    assert list(providers["partial"].models) == ["ok"]
    with pytest.raises(ValueError, match="models.dev data object"):
        parse_providers(["not", "a", "catalog"])


def test_the_document_records_source_and_fetch_time_and_round_trips():
    text = dump_document(catalog(), url=MIRROR)
    raw = json.loads(text)
    assert (raw["source"], raw["fetched_at"]) == (MIRROR, "2026-11-01T12:30:00Z")
    again = parse_document(raw, origin="snapshot")
    assert (again.fetched_at, again.origin, again.model_count) == (FETCHED, "snapshot", 3)
    assert again.providers == catalog().providers
    assert dump_document(again, url=MIRROR) == text


def test_the_document_has_one_sorted_line_per_model():
    lines = dump_document(catalog()).splitlines()
    assert lines[0] == f'{{"source":"{MODELS_DEV_URL}","fetched_at":"2026-11-01T12:30:00Z","providers":{{'
    assert lines[1] == '"alpha":{"id":"alpha","name":"Alpha","doc":"https://alpha.example/docs","models":{'
    assert lines[2] == '"a-1":{"id":"a-1","reasoning":true,"release_date":"2026-09-01"}'
    assert lines[3:5] == ["}},", '"zeta":{"id":"zeta","name":"Zeta","api":"https://api.zeta.example/v1","models":{']
    assert lines[5].startswith('"z-chat":{"id":"z-chat","name":"Z Chat","tool_call":true,') and lines[5].endswith(",")
    assert lines[6] == '"z-embed":{"id":"z-embed","type":"embedding","cost":{"input":0.02}}'
    assert lines[7:] == ["}}", "}}"]


def test_a_document_without_a_fetch_time_or_providers_is_empty():
    empty = parse_document({}, origin="cache")
    assert (empty.fetched_at, empty.model_count, empty.origin) == (None, 0, "cache")
    with pytest.raises(ValueError, match="snapshot object"):
        parse_document("[]", origin="cache")


def test_documents_are_written_atomically_and_read_back(tmp_path):
    path = tmp_path / "cache" / "models-dev.json"
    path.parent.mkdir()
    path.write_text("previous", encoding="utf-8")
    write_document(path, catalog(), url=MIRROR)
    assert path.read_text(encoding="utf-8") == dump_document(catalog(), url=MIRROR)
    assert list(path.parent.iterdir()) == [path]
    again = read_document(path, origin="cache")
    assert again.providers == catalog().providers and again.fetched_at == FETCHED
    nested = tmp_path / "a" / "b" / "models-dev.json"
    write_document(nested, catalog())
    assert read_document(nested, origin="snapshot").origin == "snapshot"


def test_unreadable_documents_raise(tmp_path):
    with pytest.raises(OSError):
        read_document(tmp_path / "missing.json", origin="cache")
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        read_document(broken, origin="cache")


def test_fetch_follows_redirects_and_parses_the_catalog():
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "models.dev":
            return httpx.Response(301, headers={"location": MIRROR})
        return httpx.Response(200, json=CATALOG)

    providers = fetch_catalog(transport=httpx.MockTransport(handle))
    assert [str(r.url) for r in seen] == [MODELS_DEV_URL, MIRROR]
    assert seen[0].headers["accept"] == "application/json"
    assert providers == parse_providers(CATALOG)


@pytest.mark.parametrize(
    ("reply", "failure"),
    [
        (httpx.Response(503, json={"error": "maintenance"}), ProviderTransient),
        (httpx.Response(404, text="not found"), ProviderRejected),
    ],
)
def test_fetch_failures_are_named_after_the_source(reply, failure):
    with pytest.raises(failure) as caught:
        fetch_catalog(MIRROR, transport=httpx.MockTransport(lambda request: reply))
    assert caught.value.provider == SOURCE_NAME == "models.dev"


def test_an_unreachable_source_is_transient():
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    with pytest.raises(ProviderTransient) as caught:
        fetch_catalog(MIRROR, timeout_s=1.0, transport=httpx.MockTransport(handle))
    assert caught.value.kind == "timeout"


@pytest.mark.parametrize("reply", [httpx.Response(200, text="<html>"), httpx.Response(200, json=["a", "list"])])
def test_a_body_that_is_not_a_catalog_is_invalid(reply):
    with pytest.raises(ValueError):
        fetch_catalog(MIRROR, transport=httpx.MockTransport(lambda request: reply))


@pytest.mark.parametrize(
    ("model", "text", "embedding"),
    [
        ({"id": "chat"}, True, False),
        ({"id": "vision", "modalities": {"input": ["text", "image"], "output": ["text"]}}, True, False),
        ({"id": "painter", "modalities": {"input": ["text"], "output": ["image"]}}, False, False),
        ({"id": "speaker", "modalities": {"input": ["text"], "output": ["text", "audio"]}}, False, False),
        ({"id": "rerank-2", "type": "reranking"}, False, False),
        ({"id": "vec", "type": "embedding"}, True, True),
        ({"id": "text-embedding-9"}, True, True),
        ({"id": "vec-2", "family": "text-embedding"}, True, True),
    ],
)
def test_text_and_embedding_models_are_recognized(model, text, embedding):
    m = DevModel.model_validate(model)
    assert (text_model(m), embedding_model(m)) == (text, embedding)
