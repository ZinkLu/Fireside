"""ElevenLabs 真实适配器的离线 HTTP / 账本契约；不验证外部声音或实际收费。"""

from __future__ import annotations

import io
import json
import math
import struct
import wave

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import GenerationId, WorldId
from fireside_llm import InMemorySecretsStore
from fireside_llm.config import ProviderEndpoint
from fireside_llm.counters import llm_call_count
from fireside_llm.errors import ProviderUnavailable
from fireside_mediagen import GenerationRequest, MediaCallContext, MediagenConfig, Prompt
from fireside_mediagen._providers.elevenlabs import ElevenLabsAdapter
from fireside_mediagen.config import MediaModelOverride, MediaRetryConfig, MediaRoutingConfig
from fireside_mediagen.models.catalog import builtin_media_catalog

FAKE_KEY = "offline-elevenlabs-key"
SFX = "elevenlabs:sound-generation"
TTS = "elevenlabs:eleven_multilingual_v2"
CTX = MediaCallContext(world_id=WorldId("wld_audio"), job_id=GenerationId("gen_audio"))


@pytest.fixture
def audio_bytes() -> bytes:
    """可由标准 WAV 解码器读取的 0.5 秒单声道 PCM 正弦音，不写磁盘。"""
    out = io.BytesIO()
    rate = 8000
    with wave.open(out, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(
            b"".join(struct.pack("<h", int(1000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(4000))
        )
    return out.getvalue()


@pytest.mark.parametrize(
    "purpose,model,options,path,body,unit,units,cost,duration_ms",
    [
        (
            "sfx",
            SFX,
            {"duration_s": 0.5},
            "/v1/sound-generation",
            {"text": "灯塔", "duration_seconds": 0.5},
            "second",
            1,
            2000,
            500,
        ),
        (
            "voice",
            TTS,
            {"voice_id": "offline-voice"},
            "/v1/text-to-speech/offline-voice",
            {"text": "灯塔", "model_id": "eleven_multilingual_v2"},
            "character",
            2,
            600,
            None,
        ),
    ],
)
async def test_generation_http_audio_quote_and_attributed_ledger(
    menv, make_media, audio_bytes, purpose, model, options, path, body, unit, units, cost, duration_ms
):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        # 即使响应声明 MPEG，也应按产物魔数识别 WAV。
        return httpx.Response(200, content=audio_bytes, headers={"content-type": "audio/mpeg"})

    gw = make_media(
        MediagenConfig(routing=MediaRoutingConfig(purpose_model={purpose: model})),
        secrets=InMemorySecretsStore({"elevenlabs": FAKE_KEY}),
        transport=httpx.MockTransport(handler),
    )
    progress = []
    try:
        quote = await gw.quote(purpose, options, 1, CTX, characters=2)
        assert not requests and llm_call_count.get() == 0
        assert quote.lines[0].unit == unit and quote.lines[0].units == units
        assert quote.total_usd_micros == cost and not quote.cost_unknown
        result = await gw.generate(
            GenerationRequest(purpose=purpose, prompt=Prompt(text="灯塔"), options=options, ctx=CTX),
            on_progress=progress.append,
        )
        assert len(requests) == 1 and llm_call_count.get() == 1
        request = requests[0]
        assert request.method == "POST" and str(request.url) == f"https://api.elevenlabs.io{path}"
        assert request.headers["xi-api-key"] == FAKE_KEY
        assert request.headers["accept"] == "audio/mpeg" and request.headers["content-type"] == "application/json"
        assert json.loads(request.content) == body
        assert [p.stage for p in progress] == ["queued", "submitted", "downloading"]
        assert len(result.outputs) == 1 and result.outputs[0].data == audio_bytes
        assert result.outputs[0].mime == "audio/wav" and result.outputs[0].duration_ms == duration_ms
        with wave.open(io.BytesIO(result.outputs[0].data)) as audio:
            assert audio.getnchannels() == 1 and audio.getsampwidth() == 2
            assert audio.getnframes() / audio.getframerate() == 0.5
        assert result.usage.unit == unit and result.usage.units == units
        # 这里是本地目录估算；响应没有供应商实际费用，不能当外部账单证明。
        assert result.usage.cost_usd_micros == cost and not result.usage.cost_unknown
        rows = await menv.rows()
        assert len(rows) == 1
        row = rows[0]
        assert row.provider == "elevenlabs" and row.model == model and row.outcome == "ok"
        assert row.purpose == "audio_generate" and row.modality == "audio"
        assert row.world_id == CTX.world_id and row.job_id == CTX.job_id
        assert row.unit_kind == unit and row.units == units and row.cost_usd_micros == cost
        assert not row.cost_unknown and row.tokens_in == row.tokens_out == 0
    finally:
        await gw.aclose()


async def test_unknown_audio_price_is_not_free_and_does_not_block_http(menv, make_media, audio_bytes):
    model = "elevenlabs:unpriced-sfx"
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=audio_bytes)

    gw = make_media(
        MediagenConfig(
            models={
                model: MediaModelOverride(
                    provider="elevenlabs",
                    modality="audio",
                    capabilities=["text_to_sfx"],
                    unit="second",
                    options={"duration_s": {"kind": "float", "min": 0.5, "max": 22, "default": 0.5}},
                )
            },
            routing=MediaRoutingConfig(purpose_model={"sfx": model}),
        ),
        secrets=InMemorySecretsStore({"elevenlabs": FAKE_KEY}),
        transport=httpx.MockTransport(handler),
    )
    try:
        quote = await gw.quote("sfx", {}, 1, CTX)
        assert quote.cost_unknown and quote.total_usd_micros == 0 and not requests
        result = await gw.generate(GenerationRequest(purpose="sfx", prompt=Prompt(text="风声"), ctx=CTX))
        assert len(requests) == 1 and result.outputs[0].mime == "audio/wav"
        assert result.usage.units == 1 and result.usage.cost_usd_micros == 0 and result.usage.cost_unknown
        (row,) = await menv.rows()
        assert row.outcome == "ok" and row.modality == "audio" and row.unit_kind == "second" and row.units == 1
        assert row.cost_usd_micros == 0 and row.cost_unknown
        assert row.job_id == CTX.job_id and row.world_id == CTX.world_id
    finally:
        await gw.aclose()


@pytest.mark.parametrize(
    "status,message,reason",
    [
        (400, "Rejected by safety system", "content_policy"),
        (401, "Invalid credential", "auth"),
        (403, "Access denied", "auth"),
        (422, "Invalid request", "request"),
    ],
)
async def test_rejection_never_retries_and_writes_one_failed_ledger(menv, make_media, status, message, reason):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, json={"detail": {"status": reason, "message": message}})

    gw = make_media(
        MediagenConfig(routing=MediaRoutingConfig(purpose_model={"sfx": SFX})),
        secrets=InMemorySecretsStore({"elevenlabs": FAKE_KEY}),
        transport=httpx.MockTransport(handler),
    )
    try:
        assert gw.config.retry.max_retries == 2  # 确认“不重试”不是通过禁用重试得到。
        with pytest.raises(DomainError) as error:
            await gw.generate(GenerationRequest(purpose="sfx", prompt=Prompt(text="风声"), ctx=CTX))
        assert error.value.code == ErrorCode.E_PROVIDER_REJECTED
        assert error.value.details["reason"] == reason and error.value.details["status"] == status
        assert len(requests) == 1 and llm_call_count.get() == 1
        (row,) = await menv.rows()
        assert row.outcome == "failed" and row.modality == "audio"
        assert row.units == 0 and row.cost_usd_micros == 0
        assert row.job_id == CTX.job_id and row.world_id == CTX.world_id
    finally:
        await gw.aclose()


async def test_rate_limit_uses_gateway_retry_and_one_logical_ledger(menv, make_media, audio_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, json={"detail": {"message": "Rate limited"}}, headers={"retry-after": "0"})
        return httpx.Response(200, content=audio_bytes)

    gw = make_media(
        MediagenConfig(retry=MediaRetryConfig(max_retries=1), routing=MediaRoutingConfig(purpose_model={"sfx": SFX})),
        secrets=InMemorySecretsStore({"elevenlabs": FAKE_KEY}),
        transport=httpx.MockTransport(handler),
    )
    try:
        result = await gw.generate(
            GenerationRequest(purpose="sfx", prompt=Prompt(text="风声"), options={"duration_s": 0.5}, ctx=CTX)
        )
        assert len(requests) == 2 and llm_call_count.get() == 1
        assert result.outputs[0].data == audio_bytes and result.usage.cost_usd_micros == 2000
        (row,) = await menv.rows()
        assert row.outcome == "ok" and row.units == 1 and row.cost_usd_micros == 2000
    finally:
        await gw.aclose()


@pytest.mark.parametrize("status,ok,detail", [(200, True, "ok"), (401, False, "unreachable")])
async def test_ping_is_authenticated_read_only_and_rejects_invalid_key(status, ok, detail):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, json={"subscription": {}})

    adapter = ElevenLabsAdapter(ProviderEndpoint(), lambda: FAKE_KEY, transport=httpx.MockTransport(handler))
    try:
        result = await adapter.ping()
        assert result.ok is ok and result.detail == detail
        assert len(requests) == 1 and requests[0].method == "GET"
        assert str(requests[0].url) == "https://api.elevenlabs.io/v1/user"
        assert requests[0].headers["xi-api-key"] == FAKE_KEY
        assert FAKE_KEY not in repr(result)
    finally:
        await adapter.aclose()


async def test_missing_key_is_rejected_without_sending_http():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise AssertionError("missing credential must not reach HTTP")

    adapter = ElevenLabsAdapter(ProviderEndpoint(), lambda: None, transport=httpx.MockTransport(handler))
    spec = next(s for s in builtin_media_catalog()[1] if s.id == SFX)
    try:
        assert (await adapter.ping()).detail == "missing_key"
        with pytest.raises(ProviderUnavailable) as error:
            await adapter.generate(
                spec, GenerationRequest(purpose="sfx", prompt=Prompt(text="风声")), {}, 1, lambda p: None, 1
            )
        assert error.value.reason == "missing_key" and not requests
    finally:
        await adapter.aclose()


@pytest.mark.parametrize("data", [b"", b'{"not":"audio"}'])
async def test_success_response_without_audio_is_rejected_without_retry(menv, make_media, data):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=data, headers={"content-type": "audio/mpeg"})

    gw = make_media(
        MediagenConfig(routing=MediaRoutingConfig(purpose_model={"sfx": SFX})),
        secrets=InMemorySecretsStore({"elevenlabs": FAKE_KEY}),
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(DomainError) as error:
            await gw.generate(
                GenerationRequest(purpose="sfx", prompt=Prompt(text="风声"), options={"duration_s": 0.5}, ctx=CTX)
            )
        assert error.value.code == ErrorCode.E_MEDIA_UNSUPPORTED and len(requests) == 1
        (row,) = await menv.rows()
        assert row.outcome == "failed" and row.modality == "audio" and row.job_id == CTX.job_id
        # HTTP 已交付一个产物，即使格式校验失败也保留目录费用估算。
        assert row.units == 1 and row.cost_usd_micros == 2000
    finally:
        await gw.aclose()
