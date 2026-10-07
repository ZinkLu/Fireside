"""OpenRouter speech wire contract and charged/cancelled ledger boundaries; no network."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import GenerationId, WorldId
from fireside_llm.secrets import InMemorySecretsStore
from fireside_mediagen import GenerationRequest, MediaCallContext, MediagenConfig, Prompt
from fireside_mediagen.config import MediaModelOverride, MediaProvidersConfig, MediaRetryConfig, MediaRoutingConfig
from fireside_llm.config import ProviderEndpoint

MODEL = "openrouter:hexgrad/kokoro-82m"
TEXT = " 你好，灰港。🙂 "
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00"  # Header only: adapter tests do not claim decoder validation.
CTX = MediaCallContext(world_id=WorldId("wld_voice"), job_id=GenerationId("gen_voice"))


def gateway(make_media, handler, *, cfg=None):
    return make_media(
        cfg
        or MediagenConfig(
            routing=MediaRoutingConfig(purpose_model={"voice": MODEL}),
            retry=MediaRetryConfig(max_retries=0),
        ),
        secrets=InMemorySecretsStore({"openrouter": "test-only-openrouter-key"}),
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.parametrize(
    "receipt,expected",
    [
        ({"id": "gen_audio", "total_cost": "0.0000123"}, 13),
        ({"id": "gen_audio", "total_cost": 0}, 0),
        ({"id": "gen_audio"}, 4 * len(TEXT)),
        ({"id": "gen_audio", "total_cost": None}, 4 * len(TEXT)),
        ({"id": "gen_audio", "total_cost": True}, 4 * len(TEXT)),
        ({"id": "gen_audio", "total_cost": -1}, 4 * len(TEXT)),
        ({"id": "gen_audio", "total_cost": "NaN"}, 4 * len(TEXT)),
        ({"id": "other_generation", "total_cost": "9"}, 4 * len(TEXT)),
    ],
)
async def test_speech_payload_receipt_and_unicode_character_quote(menv, make_media, receipt, expected):
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(
                200, content=MP3, headers={"X-Generation-Id": "gen_audio", "Content-Type": "audio/mpeg"}
            )
        return httpx.Response(200, json={"data": receipt})

    gw = gateway(make_media, handler)
    try:
        unknown = await gw.quote("voice", {}, 1, CTX)
        assert unknown.cost_unknown and unknown.total_usd_micros == 0
        empty = await gw.quote("voice", {}, 1, CTX, characters=0)
        assert not empty.cost_unknown and empty.total_usd_micros == 0
        quote = await gw.quote("voice", {}, 1, CTX, characters=len(TEXT))
        assert quote.lines[0].units == len(TEXT) and quote.total_usd_micros == 4 * len(TEXT)
        assert requests == []
        result = await gw.generate(GenerationRequest(purpose="voice", prompt=Prompt(text=TEXT), ctx=CTX))
        assert [(r.method, r.url.path) for r in requests] == [
            ("POST", "/api/v1/audio/speech"),
            ("GET", "/api/v1/generation"),
        ]
        assert json.loads(requests[0].content) == {
            "model": "hexgrad/kokoro-82m",
            "input": TEXT,
            "voice": "zf_xiaobei",
            "response_format": "mp3",
        }
        assert all(r.headers["authorization"] == "Bearer test-only-openrouter-key" for r in requests)
        assert requests[0].headers["accept"] == "audio/mpeg"
        assert requests[1].headers["accept"] == "application/json" and requests[1].url.params["id"] == "gen_audio"
        blob = result.outputs[0]
        assert blob.data == MP3 and blob.mime == "audio/mpeg" and blob.duration_ms is None
        assert blob.provider_meta["cost_source"] == ("generation" if expected in (0, 13) else "catalog_estimate")
        assert result.usage.units == len(TEXT) and result.usage.cost_usd_micros == expected
        rows = await menv.rows()
        assert len(rows) == 1
        record = rows[0]
        assert record.outcome == "ok" and record.modality == "audio" and record.unit_kind == "character"
        assert record.provider == "openrouter" and record.model == MODEL
        assert record.world_id == CTX.world_id and record.job_id == CTX.job_id
        assert record.units == len(TEXT) and record.cost_usd_micros == expected and not record.cost_unknown
    finally:
        await gw.aclose()


@pytest.mark.parametrize("failure", ["429", "timeout", "json"])
async def test_billing_failure_does_not_regenerate_audio(menv, make_media, failure):
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, content=MP3, headers={"X-Generation-Id": "gen_audio"})
        if failure == "timeout":
            raise httpx.ReadTimeout("test-only billing timeout", request=request)
        return httpx.Response(429 if failure == "429" else 200, content=b"invalid receipt")

    gw = gateway(make_media, handler)
    try:
        out = await gw.generate(GenerationRequest(purpose="voice", prompt=Prompt(text=TEXT)))
        assert len(requests) == 2 and out.usage.cost_usd_micros == 4 * len(TEXT)
        assert (await menv.rows())[0].outcome == "ok"
    finally:
        await gw.aclose()


async def test_missing_generation_id_and_custom_endpoint(make_media):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=MP3)

    cfg = MediagenConfig(
        routing=MediaRoutingConfig(purpose_model={"voice": MODEL}),
        providers=MediaProvidersConfig(openrouter=ProviderEndpoint(base_url="https://speech.example/custom/v1")),
    )
    gw = gateway(make_media, handler, cfg=cfg)
    try:
        result = await gw.generate(GenerationRequest(purpose="voice", prompt=Prompt(text=TEXT)))
        assert len(requests) == 1 and str(requests[0].url) == "https://speech.example/custom/v1/audio/speech"
        assert result.usage.cost_usd_micros == 4 * len(TEXT)
    finally:
        await gw.aclose()


async def test_cancelled_billing_propagates_and_records_delivered_characters(menv, make_media):
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, content=MP3, headers={"X-Generation-Id": "gen_audio"})
        raise asyncio.CancelledError()

    gw = gateway(make_media, handler)
    try:
        with pytest.raises(asyncio.CancelledError):
            await gw.generate(GenerationRequest(purpose="voice", prompt=Prompt(text=TEXT)))
        assert len(requests) == 2
        rows = await menv.rows()
        assert len(rows) == 1 and rows[0].outcome == "cancelled"
        assert rows[0].units == len(TEXT) and rows[0].cost_usd_micros == 4 * len(TEXT)
    finally:
        await gw.aclose()


@pytest.mark.parametrize("data", [b"invalid audio", b"RIFF\x00\x00\x00\x00WAVE"])
async def test_unusable_or_non_mp3_response_keeps_real_charge(menv, make_media, data):
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, content=data, headers={"X-Generation-Id": "gen_audio"})
        return httpx.Response(200, json={"data": {"id": "gen_audio", "total_cost": "0.0007"}})

    gw = gateway(make_media, handler)
    try:
        with pytest.raises(DomainError) as error:
            await gw.generate(GenerationRequest(purpose="voice", prompt=Prompt(text=TEXT)))
        assert error.value.code == ErrorCode.E_PROVIDER_REJECTED
        rows = await menv.rows()
        assert len(rows) == 1 and rows[0].outcome == "failed"
        assert rows[0].units == len(TEXT) and rows[0].cost_usd_micros == 700
    finally:
        await gw.aclose()


@pytest.mark.parametrize("status", [400, 401, 422, 429])
async def test_speech_http_error_no_retries_or_billing_get(menv, make_media, status):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status, json={"error": {"message": "test-only rejection"}})

    gw = gateway(make_media, handler)
    try:
        with pytest.raises(DomainError):
            await gw.generate(GenerationRequest(purpose="voice", prompt=Prompt(text=TEXT)))
        assert len(requests) == 1
        rows = await menv.rows()
        assert len(rows) == 1 and rows[0].outcome == "failed"
    finally:
        await gw.aclose()


@pytest.mark.parametrize(
    "purpose,options",
    [("sfx", {}), ("bgm", {}), ("voice", {"voice": "not-a-voice"}), ("voice", {"response_format": "pcm"})],
)
async def test_incompatible_purpose_or_options_rejected_before_http(make_media, purpose, options):
    def forbidden(request):
        raise AssertionError("HTTP must not happen")

    gw = gateway(make_media, forbidden)
    try:
        ctx = MediaCallContext(model_override=MODEL)
        with pytest.raises(DomainError) as error:
            await gw.generate(GenerationRequest(purpose=purpose, prompt=Prompt(text=TEXT), options=options, ctx=ctx))
        assert error.value.code == ErrorCode.E_VALIDATION
    finally:
        await gw.aclose()


async def test_fallback_skips_speech_model_for_sound_effects(make_media):
    cfg = MediagenConfig(
        routing=MediaRoutingConfig(
            purpose_model={"sfx": "elevenlabs:sound-generation"},
            fallbacks={"elevenlabs:sound-generation": [MODEL, "test:audio"]},
        )
    )
    gw = gateway(make_media, lambda _: pytest.fail("no HTTP"), cfg=cfg)
    try:
        assert gw.resolve_model("sfx", MediaCallContext()).id == "test:audio"
    finally:
        await gw.aclose()


async def test_explicit_model_with_unspecified_capabilities_retains_legacy_routing(make_media):
    cfg = MediagenConfig(models={MODEL: MediaModelOverride(capabilities=[])})
    gw = gateway(make_media, lambda _: pytest.fail("no HTTP"), cfg=cfg)
    try:
        assert gw.resolve_model("sfx", MediaCallContext(model_override=MODEL)).id == MODEL
    finally:
        await gw.aclose()
