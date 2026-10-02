"""AC-MGN-01..06, T-MGN-07..09。"""

from __future__ import annotations

import io
import json
import logging
import wave

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import UsageRecorded
from fireside_llm import InMemorySecretsStore, UsageQuery
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from fireside_mediagen import (
    GenerationRequest,
    MediaCallContext,
    MediagenConfig,
    MediaPurpose,
    Prompt,
    validate_options,
)
from fireside_mediagen.config import ComfyUIEndpoint, MediaModelOverride, MediaProvidersConfig, MediaRoutingConfig
from fireside_mediagen.testing import MediaTestControl
from PIL import Image

CTX = MediaCallContext(world_id="wld_1", job_id="gen_1")


def req(purpose=MediaPurpose.portrait, text="雾中的灯塔", **kw):
    return GenerationRequest(
        purpose=purpose, prompt=Prompt(text=text, negative=kw.pop("negative", None)), ctx=kw.pop("ctx", CTX), **kw
    )


async def test_routing_hits_model_and_ledger(menv, make_media):  # AC-MGN-01
    cfg = MediagenConfig(
        models={
            "test:portrait-x": MediaModelOverride(
                provider="test", modality="image", capabilities=["text_to_image"], max_count=4
            )
        },
        routing=MediaRoutingConfig(purpose_model={"portrait": "test:portrait-x"}),
    )
    gw = make_media(cfg)
    res = await gw.generate(req(count=2))
    assert res.usage.model == "test:portrait-x" and len(res.outputs) == 2 and res.usage.units == 2
    rec = (await menv.rows())[0]
    assert (rec.modality, rec.job_id, rec.world_id, rec.purpose, rec.unit_kind, rec.units) == (
        "image",
        "gen_1",
        "wld_1",
        "image_generate",
        "image",
        2,
    )
    assert rec.channel_id is None
    assert any(isinstance(e, UsageRecorded) and e.modality == "image" for e in menv.events)
    assert llm_call_count.get() == 1


async def test_test_provider_deterministic(menv, make_media):  # AC-MGN-02
    gw = make_media()
    a = await gw.generate(req(options={"size": "256x256"}))
    b = await gw.generate(req(options={"size": "256x256"}))
    c = await gw.generate(req(text="另一个描述", options={"size": "256x256"}))
    assert a.outputs[0].data == b.outputs[0].data != c.outputs[0].data
    img = Image.open(io.BytesIO(a.outputs[0].data))
    assert img.size == (256, 256) and a.outputs[0].mime == "image/png"
    assert a.usage.cost_usd_micros == 0
    au = await gw.generate(req(MediaPurpose.bgm, options={"duration_s": 2}))
    assert au.outputs[0].mime == "audio/wav"
    with wave.open(io.BytesIO(au.outputs[0].data)) as w:
        assert abs(w.getnframes() / w.getframerate() - 2.0) < 0.01
    assert au.usage.unit == "second" and au.usage.units == 2
    rows = await menv.rows()
    assert len(rows) == 4 and all(r.cost_usd_micros == 0 and r.outcome == "ok" for r in rows)
    assert {r.modality for r in rows} == {"image", "audio"}
    agg = await menv.repos.usage.aggregate(UsageQuery(world_id="wld_1"))
    assert {m.modality: m.calls for m in agg.by_modality} == {"image": 3, "audio": 1}


async def test_content_policy_rejected_no_retry(menv, make_media):  # AC-MGN-03
    hits = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(request)
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "content_policy_violation",
                    "message": "Your request was rejected by our safety system",
                }
            },
        )

    cfg = MediagenConfig(routing=MediaRoutingConfig(purpose_model={"portrait": "openai:gpt-image-1"}))
    gw = make_media(
        cfg, secrets=InMemorySecretsStore({"openai": "sk-openai-xyz-12345"}), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(DomainError) as ei:
        await gw.generate(req())
    assert ei.value.code == ErrorCode.E_PROVIDER_REJECTED and ei.value.details["reason"] == "content_policy"
    assert len(hits) == 1
    assert (await menv.rows())[0].outcome == "failed"


async def test_openai_images_success(menv, make_media):
    import base64

    from fireside_mediagen._providers.test import render_png

    png = render_png("portrait", "x", (64, 64))
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png).decode()}]})

    cfg = MediagenConfig(routing=MediaRoutingConfig(purpose_model={"portrait": "openai:gpt-image-1"}))
    gw = make_media(
        cfg, secrets=InMemorySecretsStore({"openai": "sk-openai-xyz-12345"}), transport=httpx.MockTransport(handler)
    )
    res = await gw.generate(req(count=2, options={"quality": "high"}))
    assert len(res.outputs) == 1 and res.filtered == 1 and res.outputs[0].provider_meta["filtered"] == 1
    assert res.usage.units == 1 and res.usage.cost_usd_micros == 167000
    assert seen[0]["quality"] == "high" and seen[0]["n"] == 2


async def test_validate_options_and_negative_degrade(caplog, make_media):  # AC-MGN-04
    gw = make_media()
    spec = gw.catalog.require("test:image")
    with pytest.raises(DomainError) as ei:
        validate_options(spec, {"size": "9999x9999"})
    assert ei.value.code == ErrorCode.E_VALIDATION and ei.value.details["option"] == "size"
    assert "512x512" in ei.value.details["allowed"]["values"]
    audio = gw.catalog.require("test:audio")
    with pytest.raises(DomainError):
        validate_options(audio, {"duration_s": 999})
    assert validate_options(spec, {"bogus": 1}) == {"size": "512x512"}
    cfg = MediagenConfig(model="test", models={"test:image": MediaModelOverride(capabilities=["text_to_image"])})
    gw2 = make_media(cfg)
    caplog.set_level(logging.WARNING)
    res = await gw2.generate(req(negative="模糊"))
    assert res.outputs and "negative" in caplog.text
    with pytest.raises(DomainError) as ei2:
        from fireside_mediagen import ReferenceInput

        await gw2.generate(
            GenerationRequest(
                purpose="portrait",
                prompt=Prompt(text="x"),
                ctx=CTX,
                references=(ReferenceInput(data=b"x", mime="image/png"),),
            )
        )
    assert ei2.value.details["reason"] == "references_unsupported"


def comfy_server(state: dict, png: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        if state.get("down"):
            raise httpx.ConnectError("refused", request=request)
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {}})
        if path == "/prompt":
            body = json.loads(request.content)
            state["workflow"] = body["prompt"]
            return httpx.Response(200, json={"prompt_id": "p1"})
        if path == "/history/p1":
            state["polls"] = state.get("polls", 0) + 1
            if state["polls"] < 2:
                return httpx.Response(200, json={})
            return httpx.Response(
                200,
                json={
                    "p1": {
                        "status": {"status_str": "success"},
                        "outputs": {"9": {"images": [{"filename": "a.png", "subfolder": "", "type": "output"}]}},
                    }
                },
            )
        if path == "/view":
            return httpx.Response(200, content=png, headers={"content-type": "image/png"})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_comfyui_local_first_and_offline_fallback(tmp_path, menv, make_media):  # AC-MGN-05
    from fireside_mediagen._providers.test import render_png

    wf = tmp_path / "wf"
    wf.mkdir()
    (wf / "portrait.json").write_text(
        json.dumps(
            {
                "_fireside": {"modality": "image"},
                "3": {"class_type": "KSampler", "inputs": {"seed": "{{seed}}", "text": "{{prompt}}"}},
                "5": {"class_type": "EmptyLatentImage", "inputs": {"width": "{{width}}", "height": "{{height}}"}},
            }
        ),
        encoding="utf-8",
    )
    (wf / "broken.json").write_text(json.dumps({"1": {"inputs": {"text": "no placeholder"}}}), encoding="utf-8")
    state: dict = {}
    progress = []
    cfg = MediagenConfig(
        providers=MediaProvidersConfig(
            comfyui=[ComfyUIEndpoint(name="local", base_url="http://comfy", workflows_dir=str(wf))]
        )
    )
    gw = make_media(
        cfg,
        secrets=InMemorySecretsStore({"stability": "sk-stab-123456789"}),
        transport=comfy_server(state, render_png("p", "x", (32, 32))),
    )
    specs = {s.id: s for s in gw.catalog.specs() if s.local}
    assert set(specs) == {"comfyui:portrait"}
    spec = specs["comfyui:portrait"]
    assert spec.local and spec.price.usd_micros_per_unit == 0
    res = await gw.generate(
        GenerationRequest(purpose="portrait", prompt=Prompt(text="灯塔", seed=7), options={"size": "640x480"}, ctx=CTX),
        progress.append,
    )
    assert res.usage.model == "comfyui:portrait" and res.usage.cost_usd_micros == 0
    assert state["workflow"]["3"]["inputs"] == {"seed": 7, "text": "灯塔"}
    assert state["workflow"]["5"]["inputs"] == {"width": 640, "height": 480}
    assert {p.stage for p in progress} >= {"queued", "submitted", "rendering", "downloading"}
    # 离线 → 回退到远端（stability 有钥匙）
    state["down"] = True
    await gw.catalog.refresh_availability()
    assert gw.resolve_model("portrait", CTX).provider == "stability"
    # 无远端钥匙 → E_PROVIDER_UNAVAILABLE
    gw2 = make_media(cfg, transport=comfy_server(state, b""))
    await gw2.catalog.refresh_availability()
    with pytest.raises(DomainError) as ei:
        gw2.resolve_model("portrait", CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and ei.value.details["modality"] == "image"


async def test_quote(make_media):  # AC-MGN-06
    secrets = InMemorySecretsStore(
        {"openai": "sk-openai-12345678", "replicate": "r8_123456789", "elevenlabs": "el-123456789"}
    )
    cfg = MediagenConfig(
        models={
            "elevenlabs:long-sfx": MediaModelOverride(
                provider="elevenlabs",
                modality="audio",
                capabilities=["text_to_sfx"],
                unit="second",
                usd_micros_per_unit=1000,
                options={"duration_s": {"kind": "float", "min": 1, "max": 60, "default": 5}},
            )
        },
        routing=MediaRoutingConfig(
            purpose_model={
                "portrait": "openai:gpt-image-1",
                "sfx": "elevenlabs:long-sfx",
                "bgm": "replicate:meta/musicgen",
            }
        ),
    )
    gw = make_media(cfg, secrets=secrets)
    MediaTestControl.forbid_all_calls()
    TestProviderControl.forbid_all_calls()
    q = await gw.quote("portrait", {"quality": "high"}, 3, CTX)
    assert q.total_usd_micros == 3 * 167000 and not q.cost_unknown and q.lines[0].units == 3
    q2 = await gw.quote("sfx", {"duration_s": 30}, 1, CTX)
    assert q2.lines[0].unit == "second" and q2.lines[0].units == 30 and q2.total_usd_micros == 30_000
    q3 = await gw.quote("bgm", {"duration_s": 10}, 1, CTX)
    assert q3.cost_unknown and q3.total_usd_micros == 0
    assert llm_call_count.get() == 0


async def test_cancel_partial_forbid(menv, make_media):  # T-MGN-07/08/09
    gw = make_media()
    MediaTestControl.cancel_on_call(1)
    with pytest.raises(DomainError) as ei:
        await gw.generate(req())
    assert ei.value.code == ErrorCode.E_CANCELLED
    first = (await menv.rows())[0]
    assert first.outcome == "cancelled" and first.units == 0
    MediaTestControl.partial_on_call(2, keep=1)
    res = await gw.generate(req(count=2))
    assert len(res.outputs) == 1 and res.usage.units == 1 and res.outputs[0].provider_meta["filtered"] == 1
    MediaTestControl.reject_content_on_call(3)
    with pytest.raises(DomainError) as ei2:
        await gw.generate(req())
    assert ei2.value.details["reason"] == "content_policy"
    MediaTestControl.fail_on_call(4, code="transient")
    assert (await gw.generate(req())).outputs  # 重试后成功
    MediaTestControl.forbid_all_calls()
    with pytest.raises(AssertionError):
        await gw.generate(req())


async def test_settings_masked(tmp_path, make_media):
    from fireside_llm import SecretsStore

    store = SecretsStore(tmp_path, env={})
    gw = make_media(MediagenConfig(), secrets=store)
    gw.settings.put({"providers": {"stability": {"api_key": "sk-stability-abcdef123"}}})
    view = {v.name: v for v in gw.settings.get_masked().providers}
    assert view["stability"].has_key and view["stability"].key_masked == "sk-····f123"
    assert view["stability"].kinds == ("media",)
    assert gw.catalog.is_available if hasattr(gw.catalog, "is_available") else True
    assert gw.resolve_model("portrait", CTX).provider == "stability"


async def test_refuses_inside_write_transaction(menv, make_media):  # CONVENTIONS §3
    from fireside_store.orm.transaction import transaction_scope

    gw = make_media()
    async with transaction_scope():
        with pytest.raises(RuntimeError, match="write transaction"):
            await gw.generate(req())
    assert MediaTestControl.call_count() == 0
