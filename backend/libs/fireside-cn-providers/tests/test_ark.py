"""火山方舟 Ark（Seedream）适配器的离线 HTTP 契约测试。"""

from __future__ import annotations

import base64
import json

import httpx
import pytest
from fireside_cn_providers.ark import IMAGES_PATH, ArkAdapter
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_mediagen.types import GenerationRequest, Prompt

FAKE_KEY = "offline-ark-key"
IMAGE = "ark:doubao-seedream-4-0-250828"


def make_adapter(handler, key=FAKE_KEY) -> ArkAdapter:
    return ArkAdapter(ProviderEndpoint(), lambda: key, transport=httpx.MockTransport(handler))


def get_spec(adapter: ArkAdapter):
    return next(s for s in adapter.list_models() if s.id == IMAGE)


async def test_b64_json_delivery(png_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png_bytes).decode()}]})

    adapter = make_adapter(handler)
    try:
        spec = get_spec(adapter)
        out = await adapter.generate(
            spec,
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔", negative="雾", seed=11)),
            {"size": "2048x2048"},
            1,
            lambda p: None,
            30,
        )
        assert len(requests) == 1
        request = requests[0]
        assert request.method == "POST" and request.url.path == IMAGES_PATH
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        body = json.loads(request.content)
        assert body == {
            "model": "doubao-seedream-4-0-250828",
            "prompt": "灯塔",
            "size": "2048x2048",
            "response_format": "b64_json",
            "watermark": False,
            "n": 1,
            "seed": 11,
        }
        assert "negative" not in json.dumps(body)  # Seedream 不支持负面词，网关也不会传进来
        assert len(out.blobs) == 1 and out.blobs[0].data == png_bytes
        assert out.blobs[0].mime == "image/png"
        assert out.blobs[0].width == 2048 and out.blobs[0].height == 2048 and out.blobs[0].seed == 11
        assert out.blobs[0].provider_meta["delivery"] == "base64"
        assert out.filtered == 0
    finally:
        await adapter.aclose()


async def test_url_delivery_downloads(png_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"data": [{"url": "https://tos.example/x.png?sign=1"}]})
        return httpx.Response(200, content=png_bytes)

    adapter = make_adapter(handler)
    try:
        out = await adapter.generate(
            get_spec(adapter),
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
            {"size": "2304x1728"},
            1,
            lambda p: None,
            30,
        )
        assert len(requests) == 2 and str(requests[1].url) == "https://tos.example/x.png?sign=1"
        assert out.blobs[0].data == png_bytes and out.blobs[0].mime == "image/png"
        assert out.blobs[0].width == 2304 and out.blobs[0].height == 1728
        assert out.blobs[0].provider_meta["delivery"] == "url"
    finally:
        await adapter.aclose()


async def test_symbolic_size_leaves_dimensions_unknown(png_bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png_bytes).decode()}]})

    adapter = make_adapter(handler)
    try:
        out = await adapter.generate(
            get_spec(adapter),
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
            {"size": "2K"},
            1,
            lambda p: None,
            30,
        )
        assert out.blobs[0].width is None and out.blobs[0].height is None
    finally:
        await adapter.aclose()


async def test_missing_key_sends_no_http():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise AssertionError("missing credential must not reach HTTP")

    adapter = make_adapter(handler, key=None)
    try:
        assert (await adapter.ping()).detail == "missing_key"
        with pytest.raises(ProviderUnavailable) as error:
            await adapter.generate(
                get_spec(adapter),
                GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        assert error.value.reason == "missing_key" and not requests
    finally:
        await adapter.aclose()


async def test_http_429_is_transient():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderTransient) as error:
            await adapter.generate(
                get_spec(adapter),
                GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        assert error.value.status == 429
    finally:
        await adapter.aclose()


async def test_http_401_is_auth_rejection():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid api key"}})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderRejected) as error:
            await adapter.generate(
                get_spec(adapter),
                GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        assert error.value.reason == "auth"
    finally:
        await adapter.aclose()


async def test_empty_data_is_content_policy_rejection():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderRejected) as error:
            await adapter.generate(
                get_spec(adapter),
                GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        assert error.value.reason == "content_policy"
    finally:
        await adapter.aclose()
