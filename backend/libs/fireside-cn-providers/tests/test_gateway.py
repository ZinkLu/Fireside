"""插件 provider 走 MediaGateway 全链路：entry point 发现 → 目录注册 → 路由 → 生成 → 统一账本。

离线：httpx.MockTransport 构造响应，模型产物为真实 WAV/PNG 字节。
"""

from __future__ import annotations

import base64
import json

import httpx
from fireside_kernel.ids import GenerationId, WorldId
from fireside_llm import InMemorySecretsStore
from fireside_mediagen import GenerationRequest, MediaCallContext, MediagenConfig, Prompt
from fireside_mediagen.config import MediaRoutingConfig

DASHSCOPE_TTS = "dashscope:qwen3-tts-flash"
ARK_IMAGE = "ark:doubao-seedream-4-0-250828"
CTX = MediaCallContext(world_id=WorldId("wld_cn"), job_id=GenerationId("gen_cn"))


async def test_plugin_models_are_registered_in_gateway_catalog(make_media):
    gw = make_media(MediagenConfig())
    try:
        ids = {s.id for s in gw.catalog.specs()}
        assert DASHSCOPE_TTS in ids and ARK_IMAGE in ids
        assert "minimax:speech-2.8-hd" in ids and "doubao:seed-tts-2.0" in ids
    finally:
        await gw.aclose()


async def test_dashscope_tts_gateway_generation_and_ledger(make_media, menv, wav_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "output": {"audio": {"url": "", "data": base64.b64encode(wav_bytes).decode()}, "finish_reason": "stop"},
                "usage": {"characters": 2},
            },
        )

    gw = make_media(
        MediagenConfig(routing=MediaRoutingConfig(purpose_model={"voice": DASHSCOPE_TTS})),
        secrets=InMemorySecretsStore({"dashscope": "offline-dashscope-key"}),
        transport=httpx.MockTransport(handler),
    )
    progress = []
    try:
        result = await gw.generate(
            GenerationRequest(purpose="voice", prompt=Prompt(text="灯塔"), ctx=CTX),
            on_progress=progress.append,
        )
        assert len(requests) == 1
        body = json.loads(requests[0].content)
        assert body["model"] == "qwen3-tts-flash" and body["input"]["text"] == "灯塔"
        assert [p.stage for p in progress] == ["queued", "submitted", "downloading", "downloading"]
        assert len(result.outputs) == 1 and result.outputs[0].data == wav_bytes
        assert result.outputs[0].mime == "audio/wav"
        assert result.usage.unit == "character" and result.usage.units == 2
        # 适配器按实报字符数 × 目录单价（0.8 元/万字符 ≈ 11 usd_micros/字符）回传实际费用
        assert result.usage.cost_usd_micros == 22 and not result.usage.cost_unknown
        rows = await menv.rows()
        assert len(rows) == 1
        row = rows[0]
        assert row.provider == "dashscope" and row.model == DASHSCOPE_TTS and row.outcome == "ok"
        assert row.purpose == "audio_generate" and row.modality == "audio"
        assert row.world_id == CTX.world_id and row.job_id == CTX.job_id
        assert row.unit_kind == "character" and row.units == 2 and row.cost_usd_micros == 22
        assert not row.cost_unknown
    finally:
        await gw.aclose()


async def test_ark_image_gateway_generation_and_ledger(make_media, menv, png_bytes):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png_bytes).decode()}]})

    gw = make_media(
        MediagenConfig(routing=MediaRoutingConfig(purpose_model={"scene": ARK_IMAGE})),
        secrets=InMemorySecretsStore({"ark": "offline-ark-key"}),
        transport=httpx.MockTransport(handler),
    )
    try:
        result = await gw.generate(
            GenerationRequest(purpose="scene", prompt=Prompt(text="灯塔", seed=7), ctx=CTX),
        )
        assert len(requests) == 1
        body = json.loads(requests[0].content)
        assert body["model"] == "doubao-seedream-4-0-250828" and body["seed"] == 7
        assert len(result.outputs) == 1 and result.outputs[0].data == png_bytes
        assert result.outputs[0].mime == "image/png"
        assert result.usage.unit == "image" and result.usage.units == 1
        # 目录估算：seedream-4-0 输出图 0.20 元/张 ≈ 27778 usd_micros
        assert result.usage.cost_usd_micros == 27778 and not result.usage.cost_unknown
        rows = await menv.rows()
        assert len(rows) == 1
        row = rows[0]
        assert row.provider == "ark" and row.model == ARK_IMAGE and row.outcome == "ok"
        assert row.purpose == "image_generate" and row.modality == "image"
        assert row.world_id == CTX.world_id and row.job_id == CTX.job_id
        assert row.unit_kind == "image" and row.units == 1 and row.cost_usd_micros == 27778
        assert not row.cost_unknown
    finally:
        await gw.aclose()
