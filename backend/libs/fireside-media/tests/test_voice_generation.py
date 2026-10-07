"""Speech quote/create/run agree on text, purpose and explicitly selected style (all offline)."""

from __future__ import annotations

import json

import httpx
import pytest
from fireside_kernel.errors import DomainError
from fireside_llm import InMemorySecretsStore
from fireside_media import GenerationService
from fireside_mediagen import MediagenConfig, build_media_gateway
from fireside_mediagen.config import MediaRoutingConfig

from media_helpers import make_world

MODEL = "openrouter:hexgrad/kokoro-82m"
TEXT = " 你好，灰港。🙂 "
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00"


async def test_voice_ignores_default_image_style_and_quote_matches_execution(tmp_path):
    w = await make_world(tmp_path)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=MP3)

    gw = build_media_gateway(
        MediagenConfig(routing=MediaRoutingConfig(purpose_model={"voice": MODEL})),
        repos=w.repos,
        transaction=w.transaction,
        clock=w.env.clock,
        secrets=InMemorySecretsStore({"openrouter": "test-only-voice-key"}),
        transport=httpx.MockTransport(handler),
    )
    try:
        gen = await w.build(GenerationService, gateway=gw, quoter=gw)
        async with w.env.write():
            image_style = await w.styles.create_style_preset(
                w.s.world_id,
                name="图片画风",
                model="test:image",
                negative="文字",
                prompt_prefix="画风前缀",
                options={"size": "512x512"},
                is_default=True,
            )
        async with w.env.read():
            q = await gen.quote_generation(world_id=w.s.world_id, purpose="voice", prompt={"text": TEXT})
            unknown = await gen.quote_generation(world_id=w.s.world_id, purpose="voice")
            portrait = await gen.quote_generation(world_id=w.s.world_id, purpose="portrait")
            # An explicit incompatible selection is still honored and rejected, never silently discarded.
            with pytest.raises(DomainError):
                await gen.quote_generation(world_id=w.s.world_id, purpose="voice", style_preset_id=image_style.id)
        assert q.total_usd_micros == 4 * len(TEXT) and q.lines[0].units == len(TEXT)
        assert unknown.cost_unknown and portrait.lines[0].model == "test:image" and requests == []
        async with w.env.write():
            job = await gen.create_generation(world_id=w.s.world_id, purpose="voice", prompt={"text": TEXT})
        assert job.style_preset_id is None and job.options == {}
        assert job.quote["total_usd_micros"] == q.total_usd_micros
        done = await gen.run_generation(job_id=job.id)
        assert done.status == "succeeded" and done.usage["units"] == len(TEXT)
        assert done.usage["cost_usd_micros"] == q.total_usd_micros
        assert len(requests) == 1
        assert json.loads(requests[0].content) == {
            "model": "hexgrad/kokoro-82m",
            "input": TEXT,
            "voice": "zf_xiaobei",
            "response_format": "mp3",
        }
        async with w.env.read():
            asset = (await w.repos.media_assets.by_ids(done.output_asset_ids))[0]
        assert asset.kind == "audio" and asset.role == "voice" and asset.mime == "audio/mpeg"
        assert w.blobs.read(asset.blob_ref) == MP3
        assert asset.provenance.prompt_snapshot.text == TEXT
        assert asset.provenance.prompt_snapshot.style_preset_name is None
        assert asset.provenance.prompt_snapshot.negative is None
    finally:
        await gw.aclose()


async def test_explicit_voice_style_is_preserved_and_characters_reach_quoter(tmp_path):
    w = await make_world(tmp_path)
    async with w.env.write():
        style = await w.styles.create_style_preset(
            w.s.world_id, name="配音参数", model=MODEL, options={"voice": "zm_yunxi"}, negative="用户显式选择"
        )
    async with w.env.read():
        await w.gen.quote_generation(
            world_id=w.s.world_id, purpose="voice", prompt={"text": TEXT}, style_preset_id=style.id
        )
        await w.gen.quote_generation(world_id=w.s.world_id, purpose="voice", style_preset_id=style.id)
    async with w.env.write():
        job = await w.gen.create_generation(
            world_id=w.s.world_id, purpose="voice", prompt={"text": TEXT}, style_preset_id=style.id
        )
    assert w.quoter.character_counts == [len(TEXT), None, len(TEXT)]
    assert job.style_preset_id == style.id
    assert all(call[1] == {"voice": "zm_yunxi"} and call[3].model_override == MODEL for call in w.quoter.calls)
    started = await w.gen._start(job.id)
    assert started.style.id == style.id and started.style.negative == "用户显式选择"
