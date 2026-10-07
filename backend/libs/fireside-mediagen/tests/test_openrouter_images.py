"""OpenRouter Image API contract; every HTTP interaction uses MockTransport."""

from __future__ import annotations

import base64
import io
import json
from dataclasses import replace

import httpx
import pytest
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_mediagen._providers.base import MediaResponseRejected
from fireside_mediagen._providers.openrouter_images import OpenRouterImagesAdapter
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.purposes import Modality
from fireside_mediagen.types import GenerationRequest, Prompt, ReferenceInput
from PIL import Image

SPEC = MediaModelSpec(
    id="openrouter:recraft/recraft-v4.1-flash",
    provider="openrouter",
    modality=Modality.image,
    capabilities=frozenset({"text_to_image", "image_to_image", "seed"}),
    max_count=6,
)


def image_bytes(format="PNG", size=(19, 11)):
    out = io.BytesIO()
    Image.new("RGB", size, (83, 127, 199)).save(out, format=format)
    return out.getvalue()


def body(data, **kw):
    return {"data": [{"b64_json": base64.b64encode(data).decode(), "media_type": "image/png"}], **kw}


async def test_request_forwards_documented_options_references_and_routing():
    seen = []
    raw = image_bytes("JPEG", (23, 17))

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=body(raw, usage={"cost": "0.0070001"}))

    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(), lambda: "unit-test-key", transport=httpx.MockTransport(handler)
    )
    progress = []
    options = {
        "resolution": "1K",
        "aspect_ratio": "16:9",
        "size": "auto",
        "quality": "high",
        "output_format": "jpeg",
        "background": "opaque",
        "output_compression": 80,
        "seed": 0,
        "unrecognised": "discard",
    }
    references = (
        ReferenceInput(data=image_bytes(), mime="image/png"),
        ReferenceInput(data=raw, mime="image/jpeg", role="style"),
    )
    req = GenerationRequest(purpose="portrait", prompt=Prompt(text="海边的灯塔", seed=99), references=references)
    routing = {"only": ["recraft"], "allow_fallbacks": False}
    try:
        result = await adapter.generate(replace(SPEC, meta={"provider": routing}), req, options, 2, progress.append, 35)
        assert len(seen) == 1 and seen[0].method == "POST"
        assert str(seen[0].url) == "https://openrouter.ai/api/v1/images"
        assert seen[0].headers["authorization"] == "Bearer unit-test-key"
        assert seen[0].extensions["timeout"]["read"] == 35
        payload = json.loads(seen[0].content)
        assert (
            payload["model"] == "recraft/recraft-v4.1-flash" and payload["prompt"] == "海边的灯塔" and payload["n"] == 2
        )
        assert {k: payload[k] for k in options if k != "unrecognised"} == {
            k: v for k, v in options.items() if k != "unrecognised"
        }
        assert "unrecognised" not in payload and payload["provider"] == routing
        assert len(payload["input_references"]) == 2
        for ref, sent in zip(references, payload["input_references"], strict=True):
            assert sent == {
                "type": "image_url",
                "image_url": {"url": f"data:{ref.mime};base64,{base64.b64encode(ref.data).decode()}"},
            }
        blob = result.blobs[0]
        assert (blob.mime, blob.width, blob.height, blob.seed) == ("image/jpeg", 23, 17, 0)
        assert blob.data == raw and result.filtered == 1 and result.cost_usd_micros == 7001
        assert [(p.stage, p.done, p.total) for p in progress] == [("submitted", 0, 2), ("downloading", 1, 2)]
        assert result.meta["usage"]["cost"] == "0.0070001"
    finally:
        await adapter.aclose()


@pytest.mark.parametrize("format,mime", [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
async def test_actual_image_type_dimensions_and_prompt_seed(format, mime):
    raw = image_bytes(format)
    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(base_url="https://images.test/custom/api/"),
        lambda: "unit-test-key",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body(raw))),
    )
    try:
        result = await adapter.generate(
            SPEC,
            GenerationRequest(purpose="scene", prompt=Prompt(text="scene", seed=7)),
            {"size": "2048x2048"},
            1,
            lambda p: None,
            10,
        )
        assert (result.blobs[0].mime, result.blobs[0].width, result.blobs[0].height, result.blobs[0].seed) == (
            mime,
            19,
            11,
            7,
        )
        assert result.cost_usd_micros is None
    finally:
        await adapter.aclose()


@pytest.mark.parametrize(
    "cost,expected",
    [
        (0, 0),
        (0.04, 40000),
        ("0.0000001", 1),
        ("NaN", None),
        ("Infinity", None),
        ("-0.1", None),
        (True, None),
        ("bad", None),
    ],
)
async def test_reported_cost_is_decimal_total_cost_without_binary_rounding(cost, expected):
    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(),
        lambda: "unit-test-key",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=body(image_bytes(), usage={"cost": cost}))
        ),
    )
    try:
        result = await adapter.generate(
            SPEC, GenerationRequest(purpose="portrait", prompt=Prompt(text="portrait")), {}, 4, lambda p: None, 10
        )
        assert result.cost_usd_micros == expected  # 不按请求张数再次乘本次总费用。
    finally:
        await adapter.aclose()


@pytest.mark.parametrize(
    "response,reason",
    [
        (httpx.Response(200, json={"data": []}), "empty_output"),
        (httpx.Response(200, json={}), "invalid_response"),
        (httpx.Response(200, json={"data": [None]}), "invalid_response"),
        (httpx.Response(200, json={"data": [{"b64_json": "%%%"}]}), "invalid_response"),
        (httpx.Response(200, json=body(b"not an image")), "invalid_response"),
        (httpx.Response(200, json=body(image_bytes()[:40])), "invalid_response"),
        (httpx.Response(200, content=b"not json"), "invalid_response"),
    ],
)
async def test_empty_and_malformed_outputs_are_non_retryable(response, reason):
    hits = []

    def handler(request):
        hits.append(request)
        return response

    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(), lambda: "unit-test-key", transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(ProviderRejected) as caught:
            await adapter.generate(
                SPEC, GenerationRequest(purpose="portrait", prompt=Prompt(text="portrait")), {}, 1, lambda p: None, 10
            )
        assert caught.value.reason == reason and len(hits) == 1
    finally:
        await adapter.aclose()


@pytest.mark.parametrize(
    "status,error,reason",
    [
        (401, ProviderRejected, "auth"),
        (403, ProviderRejected, "auth"),
        (429, ProviderTransient, None),
        (502, ProviderTransient, None),
        (400, ProviderRejected, "request"),
    ],
)
async def test_http_errors_retain_gateway_retry_classification(status, error, reason):
    hits = []

    def handler(request):
        hits.append(request)
        return httpx.Response(status, json={"error": {"message": "provider error"}}, headers={"retry-after": "2.5"})

    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(), lambda: "unit-test-key", transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(error) as caught:
            await adapter.generate(
                SPEC, GenerationRequest(purpose="portrait", prompt=Prompt(text="portrait")), {}, 1, lambda p: None, 10
            )
        assert caught.value.status == status and len(hits) == 1
        if reason:
            assert caught.value.reason == reason
        else:
            assert caught.value.retry_after_s == 2.5
    finally:
        await adapter.aclose()


async def test_ping_is_read_only_and_missing_key_never_calls_http():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": {"label": "private account label", "limit_remaining": 123}})

    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(), lambda: "unit-test-key", transport=httpx.MockTransport(handler)
    )
    missing = OpenRouterImagesAdapter(ProviderEndpoint(), lambda: None, transport=httpx.MockTransport(handler))
    try:
        assert (await adapter.ping()).ok
        assert len(seen) == 1 and seen[0].method == "GET" and seen[0].url.path == "/api/v1/key"
        assert (await missing.ping()).detail == "missing_key"
        with pytest.raises(ProviderUnavailable) as caught:
            await missing.generate(
                SPEC, GenerationRequest(purpose="portrait", prompt=Prompt(text="portrait")), {}, 1, lambda p: None, 10
            )
        assert caught.value.reason == "missing_key" and len(seen) == 1
    finally:
        await adapter.aclose()
        await missing.aclose()


async def test_ping_preserves_auth_error_and_generation_translates_timeout():
    seen = []

    def unauthorized(request):
        seen.append(request)
        # 公开模型目录不能证明密钥有效。
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": []})
        return httpx.Response(401, json={"error": {"message": "invalid credentials"}})

    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(),
        lambda: "unit-test-key",
        transport=httpx.MockTransport(unauthorized),
    )

    def timeout(request):
        raise httpx.ReadTimeout("timeout", request=request)

    timed = OpenRouterImagesAdapter(ProviderEndpoint(), lambda: "unit-test-key", transport=httpx.MockTransport(timeout))
    try:
        availability = await adapter.ping()
        assert not availability.ok and availability.detail == "auth"
        assert len(seen) == 1 and seen[0].url.path == "/api/v1/key"
        with pytest.raises(ProviderTransient) as caught:
            await timed.generate(
                SPEC, GenerationRequest(purpose="portrait", prompt=Prompt(text="portrait")), {}, 1, lambda p: None, 10
            )
        assert caught.value.kind == "timeout"
    finally:
        await adapter.aclose()
        await timed.aclose()


@pytest.mark.parametrize("response", [httpx.Response(200, json={"data": []}), httpx.Response(200, content=b"not json")])
async def test_ping_rejects_malformed_key_response(response):
    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(), lambda: "unit-test-key", transport=httpx.MockTransport(lambda request: response)
    )
    try:
        availability = await adapter.ping()
        assert not availability.ok and availability.detail == "invalid_response"
    finally:
        await adapter.aclose()


@pytest.mark.parametrize(
    "data", [[], [{"b64_json": "%%%"}], [{"b64_json": base64.b64encode(b"broken image").decode()}], [None]]
)
async def test_reported_cost_survives_invalid_or_empty_image_response(data):
    adapter = OpenRouterImagesAdapter(
        ProviderEndpoint(),
        lambda: "unit-test-key",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"data": data, "usage": {"cost": "0.007"}})
        ),
    )
    try:
        with pytest.raises(MediaResponseRejected) as caught:
            await adapter.generate(
                SPEC, GenerationRequest(purpose="portrait", prompt=Prompt(text="portrait")), {}, 1, lambda p: None, 10
            )
        assert caught.value.cost_usd_micros == 7000
        assert caught.value.reason in ("empty_output", "invalid_response")
        assert not hasattr(caught.value, "response") and "b64_json" not in str(caught.value)
    finally:
        await adapter.aclose()
