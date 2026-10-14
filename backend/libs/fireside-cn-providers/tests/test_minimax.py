"""MiniMax 适配器的离线 HTTP 契约测试。"""

from __future__ import annotations

import base64
import json

import httpx
import pytest
from fireside_cn_providers.minimax import IMAGE_PATH, TTS_PATH, MiniMaxAdapter
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_mediagen.types import GenerationRequest, Prompt

FAKE_KEY = "offline-minimax-key"
TTS = "minimax:speech-2.8-hd"
IMAGE = "minimax:image-01"


def make_adapter(handler, key=FAKE_KEY) -> MiniMaxAdapter:
    return MiniMaxAdapter(ProviderEndpoint(), lambda: key, transport=httpx.MockTransport(handler))


def get_spec(adapter: MiniMaxAdapter, model_id: str):
    return next(s for s in adapter.list_models() if s.id == model_id)


async def test_tts_hex_delivery(mp3_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "data": {"audio": mp3_bytes.hex(), "status": 2},
                "extra_info": {"usage_characters": 26, "audio_length": 9900},
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = make_adapter(handler)
    try:
        spec = get_spec(adapter, TTS)
        out = await adapter.generate(
            spec,
            GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
            {"voice": "female-shaonv", "speed": 1.5, "response_format": "mp3", "emotion": "happy"},
            1,
            lambda p: None,
            30,
        )
        assert len(requests) == 1
        request = requests[0]
        assert request.method == "POST" and request.url.path == TTS_PATH
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        body = json.loads(request.content)
        assert body["model"] == "speech-2.8-hd" and body["text"] == "灯塔"
        assert body["voice_setting"] == {
            "voice_id": "female-shaonv",
            "speed": 1.5,
            "vol": 1.0,
            "pitch": 0,
            "emotion": "happy",
        }
        assert body["audio_setting"]["format"] == "mp3" and body["output_format"] == "hex"
        assert len(out.blobs) == 1
        assert out.blobs[0].data == mp3_bytes and out.blobs[0].mime == "audio/mpeg"
        assert out.blobs[0].duration_ms == 9900
        assert out.blobs[0].provider_meta["usage_characters"] == 26
        assert out.cost_usd_micros == 26 * 49  # ¥3.5/万字符 ≈ 49 usd_micros/字符（实报字符 × 目录单价）
    finally:
        await adapter.aclose()


async def test_image_base64_delivery_and_aspect_ratio_mapping(png_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "data": {"image_base64": [base64.b64encode(png_bytes).decode()]},
                "metadata": {"success_count": 1, "failed_count": 0},
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = make_adapter(handler)
    try:
        spec = get_spec(adapter, IMAGE)
        out = await adapter.generate(
            spec,
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔", seed=7)),
            {"size": "1024x576"},
            1,
            lambda p: None,
            30,
        )
        body = json.loads(requests[0].content)
        assert requests[0].url.path == IMAGE_PATH
        assert body["model"] == "image-01" and body["prompt"] == "灯塔"
        assert body["aspect_ratio"] == "16:9" and body["seed"] == 7
        assert body["response_format"] == "base64" and body["prompt_optimizer"] is False
        assert body["aigc_watermark"] is False
        assert len(out.blobs) == 1 and out.blobs[0].data == png_bytes
        assert out.blobs[0].mime == "image/png"
        assert out.blobs[0].width == 1024 and out.blobs[0].height == 576
        assert out.filtered == 0
    finally:
        await adapter.aclose()


@pytest.mark.parametrize(
    "size,ratio",
    [
        ("1024x1024", "1:1"),
        ("576x1024", "9:16"),
        ("1024x768", "4:3"),
        ("768x1024", "3:4"),
        ("1152x768", "3:2"),
        ("768x1152", "2:3"),
        ("1344x576", "21:9"),
    ],
)
async def test_image_size_enum_maps_to_supported_aspect_ratios(png_bytes, size, ratio):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["aspect_ratio"])
        return httpx.Response(
            200,
            json={
                "data": {"image_base64": [base64.b64encode(png_bytes).decode()]},
                "metadata": {"success_count": 1, "failed_count": 0},
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = make_adapter(handler)
    try:
        await adapter.generate(
            get_spec(adapter, IMAGE),
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
            {"size": size},
            1,
            lambda p: None,
            30,
        )
        assert seen == [ratio]
    finally:
        await adapter.aclose()


async def test_image_partial_moderation_reports_filtered(png_bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {"image_base64": [base64.b64encode(png_bytes).decode()]},
                "metadata": {"success_count": 1, "failed_count": 1},
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = make_adapter(handler)
    try:
        out = await adapter.generate(
            get_spec(adapter, IMAGE),
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
            {},
            2,
            lambda p: None,
            30,
        )
        assert len(out.blobs) == 1 and out.filtered == 1
    finally:
        await adapter.aclose()


async def test_image_full_moderation_is_content_policy():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {"image_base64": []},
                "metadata": {"success_count": 0, "failed_count": 2},
                "base_resp": {"status_code": 0, "status_msg": "success"},
            },
        )

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderRejected) as error:
            await adapter.generate(
                get_spec(adapter, IMAGE),
                GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔")),
                {},
                2,
                lambda p: None,
                30,
            )
        assert error.value.reason == "content_policy"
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
                get_spec(adapter, TTS),
                GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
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
        return httpx.Response(429, json={"error": "rate limited"})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderTransient):
            await adapter.generate(
                get_spec(adapter, TTS),
                GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
    finally:
        await adapter.aclose()


async def test_http_401_is_auth_rejection():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"base_resp": {"status_code": 1004, "status_msg": "invalid token"}})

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
    "status_code,expected,reason",
    [
        (1001, "transient", None),
        (1002, "transient", None),
        (1004, "rejected", "auth"),
        (1026, "rejected", "content_policy"),
        (1042, "rejected", "request"),
        (9999, "rejected", "request"),
    ],
)
async def test_base_resp_status_code_classification(status_code, expected, reason):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"base_resp": {"status_code": status_code, "status_msg": "boom"}})

    adapter = make_adapter(handler)
    try:
        exc_type = ProviderTransient if expected == "transient" else ProviderRejected
        with pytest.raises(exc_type) as error:
            await adapter.generate(
                get_spec(adapter, TTS),
                GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        if reason:
            assert error.value.reason == reason
    finally:
        await adapter.aclose()
