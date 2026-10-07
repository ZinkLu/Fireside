"""OpenRouter 路由、真实返回费用与共享账本边界（全离线）。"""

from __future__ import annotations

import base64
import json

import httpx
import pytest
from fireside_kernel.ids import GenerationId, WorldId
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm.secrets import InMemorySecretsStore
from fireside_mediagen import GenerationRequest, MediaCallContext, MediagenConfig, Prompt
from fireside_mediagen._providers.test import render_png
from fireside_mediagen.config import MediaRoutingConfig

MODEL = "openrouter:recraft/recraft-v4.1-flash"


@pytest.mark.parametrize("reported_cost,expected", [(0.0084011, 8402), (0, 0), (None, 7000)])
async def test_openrouter_reported_cost_overrides_quote_and_reaches_ledger(menv, make_media, reported_cost, expected):
    png = render_png("cover", "harbor", (80, 45))
    requests = []

    def handler(request):
        requests.append(request)
        payload = {"data": [{"b64_json": base64.b64encode(png).decode(), "media_type": "image/png"}]}
        if reported_cost is not None:
            payload["usage"] = {"cost": reported_cost}
        return httpx.Response(200, json=payload)

    secrets = InMemorySecretsStore(env={"OPENROUTER_API_KEY": "test-openrouter-key"})
    assert secrets.source("openrouter") == "env" and "openrouter" in secrets.names()
    cfg = MediagenConfig(routing=MediaRoutingConfig(purpose_model={"cover": MODEL}))
    gw = make_media(cfg, secrets=secrets, transport=httpx.MockTransport(handler))
    ctx = MediaCallContext(world_id=WorldId("wld_harbor"), job_id=GenerationId("gen_cover"))
    try:
        quote = await gw.quote("cover", {"aspect_ratio": "16:9"}, 1, ctx)
        result = await gw.generate(
            GenerationRequest(
                purpose="cover", prompt=Prompt(text="Foggy harbor"), options={"aspect_ratio": "16:9"}, ctx=ctx
            )
        )
        assert quote.total_usd_micros == 7000
        assert result.usage.cost_usd_micros == expected and not result.usage.cost_unknown
        assert len(requests) == 1 and requests[0].url == "https://openrouter.ai/api/v1/images"
        sent = json.loads(requests[0].content)
        assert sent["model"] == "recraft/recraft-v4.1-flash" and sent["n"] == 1
        assert sent["provider"] == {"only": ["recraft"], "allow_fallbacks": False}
        assert (result.outputs[0].width, result.outputs[0].height) == (80, 45)
        rows = await menv.rows()
        assert len(rows) == 1
        record = rows[0]
        assert record.provider == "openrouter" and record.model == MODEL
        assert record.job_id == ctx.job_id and record.world_id == ctx.world_id
        assert record.outcome == "ok" and record.modality == "image" and record.units == 1
        assert record.cost_usd_micros == expected and not record.cost_unknown
        masked = next(p for p in gw.settings.get_masked().providers if p.name == "openrouter")
        assert masked.has_key and masked.kinds == ("media",)
        assert masked.base_url == "https://openrouter.ai/api/v1"
        assert "test-openrouter-key" not in repr(masked)
    finally:
        await gw.aclose()


async def test_billed_but_unusable_image_still_records_actual_cost(menv, make_media):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [{"b64_json": base64.b64encode(b"damaged image").decode()}],
                "usage": {"cost": "0.007"},
            },
        )

    gw = make_media(
        MediagenConfig(routing=MediaRoutingConfig(purpose_model={"cover": MODEL})),
        secrets=InMemorySecretsStore({"openrouter": "test-openrouter-key"}),
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(DomainError) as error:
            await gw.generate(GenerationRequest(purpose="cover", prompt=Prompt(text="Harbor")))
        assert error.value.code == ErrorCode.E_PROVIDER_REJECTED
        rows = await menv.rows()
        assert len(rows) == 1 and rows[0].outcome == "failed"
        assert rows[0].cost_usd_micros == 7000 and not rows[0].cost_unknown
    finally:
        await gw.aclose()
