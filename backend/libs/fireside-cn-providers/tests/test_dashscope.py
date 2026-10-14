"""DashScope 适配器的离线 HTTP 契约测试（httpx.MockTransport；不发真实请求）。"""

from __future__ import annotations

import base64
import json

import httpx
import pytest
from fireside_cn_providers.dashscope import GENERATION_PATH, DashScopeAdapter
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_mediagen.types import GenerationRequest, Prompt

FAKE_KEY = "offline-dashscope-key"
TTS = "dashscope:qwen3-tts-flash"
IMAGE = "dashscope:qwen-image-2.0-pro"


def make_adapter(handler, key=FAKE_KEY) -> DashScopeAdapter:
    return DashScopeAdapter(ProviderEndpoint(), lambda: key, transport=httpx.MockTransport(handler))


def get_spec(adapter: DashScopeAdapter, model_id: str):
    return next(s for s in adapter.list_models() if s.id == model_id)


async def test_tts_base64_delivery(wav_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "output": {
                    "audio": {"url": "", "data": base64.b64encode(wav_bytes).decode()},
                    "finish_reason": "stop",
                },
                "usage": {"characters": 195},
            },
        )

    adapter = make_adapter(handler)
    try:
        spec = get_spec(adapter, TTS)
        progress = []
        out = await adapter.generate(
            spec,
            GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
            {"voice": "Cherry", "language_type": "Chinese"},
            1,
            progress.append,
            30,
        )
        assert len(requests) == 1
        request = requests[0]
        assert request.method == "POST" and request.url.path == GENERATION_PATH
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        body = json.loads(request.content)
        assert body == {
            "model": "qwen3-tts-flash",
            "input": {"text": "灯塔", "voice": "Cherry", "language_type": "Chinese"},
        }
        assert [p.stage for p in progress] == ["submitted", "downloading", "downloading"]
        assert len(out.blobs) == 1 and out.blobs[0].data == wav_bytes
        assert out.blobs[0].mime == "audio/wav"
        assert out.blobs[0].provider_meta["characters"] == 195
        assert out.blobs[0].provider_meta["delivery"] == "base64"
        # 195 字符 × 11 usd_micros（占位价）
        assert out.cost_usd_micros == 195 * 11
    finally:
        await adapter.aclose()


async def test_tts_url_delivery_downloads_signed_oss_url(wav_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "output": {
                        "audio": {"url": "https://oss.example/audio.wav?Expires=1", "data": ""},
                        "finish_reason": "stop",
                    },
                    "usage": {"characters": 3},
                },
            )
        return httpx.Response(200, content=wav_bytes)

    adapter = make_adapter(handler)
    try:
        spec = get_spec(adapter, TTS)
        out = await adapter.generate(
            spec, GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")), {}, 1, lambda p: None, 30
        )
        assert len(requests) == 2
        assert str(requests[1].url) == "https://oss.example/audio.wav?Expires=1"
        assert "authorization" not in requests[1].headers  # OSS 签名 URL 不带鉴权头
        assert out.blobs[0].data == wav_bytes and out.blobs[0].mime == "audio/wav"
        assert out.blobs[0].provider_meta["delivery"] == "url"
    finally:
        await adapter.aclose()


async def test_image_maps_size_to_star_format_and_downloads_urls(png_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "output": {
                        "choices": [
                            {
                                "message": {
                                    "content": [
                                        {"image": "https://oss.example/a.png?Expires=1"},
                                        {"image": "https://oss.example/b.png?Expires=1"},
                                    ]
                                }
                            }
                        ]
                    },
                    "usage": {"image_count": 2, "width": 2688, "height": 1536},
                },
            )
        return httpx.Response(200, content=png_bytes)

    adapter = make_adapter(handler)
    try:
        spec = get_spec(adapter, IMAGE)
        out = await adapter.generate(
            spec,
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔", negative="雾", seed=42)),
            {"size": "2688x1536"},
            2,
            lambda p: None,
            30,
        )
        assert len(requests) == 3  # 1 次生成 + 2 次下载
        body = json.loads(requests[0].content)
        assert body["model"] == "qwen-image-2.0-pro"
        assert body["input"]["messages"] == [{"role": "user", "content": [{"text": "灯塔"}]}]
        assert body["parameters"]["size"] == "2688*1536"  # x → *
        assert body["parameters"]["negative_prompt"] == "雾" and body["parameters"]["seed"] == 42
        assert body["parameters"]["n"] == 2
        assert len(out.blobs) == 2 and out.filtered == 0
        for blob in out.blobs:
            assert blob.data == png_bytes and blob.mime == "image/png"
            assert blob.width == 2688 and blob.height == 1536 and blob.seed == 42
    finally:
        await adapter.aclose()


async def test_missing_key_sends_no_http(wav_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise AssertionError("missing credential must not reach HTTP")

    adapter = make_adapter(handler, key=None)
    try:
        assert (await adapter.ping()).detail == "missing_key"
        spec = get_spec(adapter, TTS)
        with pytest.raises(ProviderUnavailable) as error:
            await adapter.generate(
                spec, GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")), {}, 1, lambda p: None, 1
            )
        assert error.value.reason == "missing_key" and not requests
    finally:
        await adapter.aclose()


async def test_http_429_is_transient():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"code": "Throttling", "message": "rate limited"})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderTransient) as error:
            await adapter.generate(
                get_spec(adapter, TTS),
                GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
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
        return httpx.Response(401, json={"code": "InvalidApiKey", "message": "bad key"})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderRejected) as error:
            await adapter.generate(
                get_spec(adapter, TTS),
                GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        assert error.value.reason == "auth"
    finally:
        await adapter.aclose()


@pytest.mark.parametrize(
    "code,expected",
    [
        ("Throttling", "transient"),
        ("InvalidApiKey", "auth"),
        ("DataInspectionFailed", "content_policy"),
        ("InvalidParameter", "request"),
    ],
)
async def test_http_200_with_biz_code_is_classified(code, expected):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": code, "message": "boom", "output": {}})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderFailure_for(expected)) as error:
            await adapter.generate(
                get_spec(adapter, TTS),
                GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        if expected != "transient":
            assert error.value.reason == expected
    finally:
        await adapter.aclose()


def ProviderFailure_for(expected: str):
    return ProviderTransient if expected == "transient" else ProviderRejected


async def test_ping_with_key_is_unverified():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("ping must not send HTTP")

    adapter = make_adapter(handler)
    try:
        result = await adapter.ping()
        assert result.ok and result.detail == "unverified"
    finally:
        await adapter.aclose()
