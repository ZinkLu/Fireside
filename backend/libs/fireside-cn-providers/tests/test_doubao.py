"""豆包语音适配器的离线 HTTP 契约测试（chunked JSON 行流按整 body 解析）。"""

from __future__ import annotations

import base64
import json
import uuid

import httpx
import pytest
from fireside_cn_providers.doubao import TTS_PATH, DoubaoTTSAdapter
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_mediagen.types import GenerationRequest, Prompt

FAKE_KEY = "offline-doubao-key"
TTS = "doubao:seed-tts-2.0"


def make_adapter(handler, key=FAKE_KEY) -> DoubaoTTSAdapter:
    return DoubaoTTSAdapter(ProviderEndpoint(), lambda: key, transport=httpx.MockTransport(handler))


def get_spec(adapter: DoubaoTTSAdapter):
    return next(s for s in adapter.list_models() if s.id == TTS)


def chunked_lines(audio: bytes, *, chunks: int = 2, text_words: int = 26) -> str:
    b64 = base64.b64encode(audio).decode()
    step = max(1, len(b64) // chunks)
    parts = [b64[i : i + step] for i in range(0, len(b64), step)]
    lines = [json.dumps({"code": 0, "message": "OK", "data": part}) for part in parts]
    lines.append(json.dumps({"code": 0, "message": "OK", "data": "", "usage": {"text_words": text_words}}))
    return "\n".join(lines) + "\n"


async def test_chunked_stream_is_reassembled(mp3_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=chunked_lines(mp3_bytes, chunks=3, text_words=26))

    adapter = make_adapter(handler)
    try:
        spec = get_spec(adapter)
        out = await adapter.generate(
            spec,
            GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
            {"voice": "zh_male_dayi_uranus_bigtts", "speed": 1.5, "response_format": "mp3"},
            1,
            lambda p: None,
            30,
        )
        assert len(requests) == 1
        request = requests[0]
        assert request.method == "POST" and request.url.path == TTS_PATH
        assert request.headers["X-Api-Key"] == FAKE_KEY
        assert request.headers["X-Api-Resource-Id"] == "seed-tts-2.0"
        uuid.UUID(request.headers["X-Api-Request-Id"])  # 合法 uuid4
        body = json.loads(request.content)
        req_params = body["req_params"]
        assert req_params["text"] == "灯塔" and req_params["speaker"] == "zh_male_dayi_uranus_bigtts"
        assert req_params["audio_params"]["format"] == "mp3"
        assert req_params["audio_params"]["speech_rate"] == 50  # speed 1.5 → (1.5-1)*100
        assert len(out.blobs) == 1
        assert out.blobs[0].data == mp3_bytes and out.blobs[0].mime == "audio/mpeg"
        assert out.blobs[0].provider_meta["text_words"] == 26
        assert out.cost_usd_micros == 26 * 42  # 3 元/万字符 ≈ 42 usd_micros/字符
    finally:
        await adapter.aclose()


@pytest.mark.parametrize(
    "speed,expected",
    [
        (1.0, 0),
        (0.5, -50),
        (2.0, 100),
        (0.25, -50),  # 夹到下界
        (4.0, 100),  # 夹到上界
    ],
)
async def test_speed_maps_to_speech_rate(mp3_bytes, speed, expected):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["req_params"]["audio_params"]["speech_rate"])
        return httpx.Response(200, text=chunked_lines(mp3_bytes))

    adapter = make_adapter(handler)
    try:
        await adapter.generate(
            get_spec(adapter),
            GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
            {"speed": speed},
            1,
            lambda p: None,
            30,
        )
        assert seen == [expected]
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
        return httpx.Response(429, json={"message": "rate limited"})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderTransient):
            await adapter.generate(
                get_spec(adapter),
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
        return httpx.Response(401, json={"message": "invalid api key"})

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderRejected) as error:
            await adapter.generate(
                get_spec(adapter),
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
    "code,expected,reason",
    [
        (3003, "transient", None),
        (3005, "transient", None),
        (3031, "transient", None),
        (3050, "rejected", "auth"),
        (3001, "rejected", "request"),
        (3010, "rejected", "request"),
        (3011, "rejected", "request"),
        (9999, "rejected", "request"),
    ],
)
async def test_stream_error_code_classification(code, expected, reason):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=json.dumps({"code": code, "message": "boom"}) + "\n")

    adapter = make_adapter(handler)
    try:
        exc_type = ProviderTransient if expected == "transient" else ProviderRejected
        with pytest.raises(exc_type) as error:
            await adapter.generate(
                get_spec(adapter),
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


async def test_empty_stream_is_rejected_as_invalid_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=json.dumps({"code": 0, "message": "OK", "usage": {"text_words": 3}}) + "\n")

    adapter = make_adapter(handler)
    try:
        with pytest.raises(ProviderRejected) as error:
            await adapter.generate(
                get_spec(adapter),
                GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔")),
                {},
                1,
                lambda p: None,
                1,
            )
        assert error.value.reason == "invalid_response"
    finally:
        await adapter.aclose()
