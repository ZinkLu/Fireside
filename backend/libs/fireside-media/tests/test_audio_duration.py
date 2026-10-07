"""Generated audio metadata is best effort, outside the write transaction and event loop."""

from __future__ import annotations

import threading

import pytest
from fireside_kernel.context import write_transaction
from fireside_media import GenerationService
from fireside_mediagen.purposes import Unit
from fireside_mediagen.types import GeneratedBlob, GenerationResult, MediaUsage

from media_helpers import make_world, png_bytes, wav_bytes


class DeliveredGateway:
    def __init__(self, output):
        self.output = output
        self.calls = 0

    async def generate(self, req, **kwargs):
        self.calls += 1
        return GenerationResult(
            outputs=(self.output,),
            usage=MediaUsage(
                units=7,
                unit=Unit.character,
                cost_usd_micros=28,
                cost_unknown=False,
                model="test:audio",
                latency_ms=1,
            ),
        )


async def _generate(w, output, probe, *, purpose="voice"):
    gateway = DeliveredGateway(output)
    service = await w.build(GenerationService, gateway=gateway, audio_probe=probe)
    async with w.env.write():
        job = await service.create_generation(world_id=w.s.world_id, purpose=purpose, prompt={"text": "读出这句台词。"})
    done = await service.run_generation(job_id=job.id)
    assert done.status == "succeeded"
    assert gateway.calls == 1
    assert done.usage["units"] == 7 and done.usage["cost_usd_micros"] == 28
    async with w.env.read():
        asset = (await w.repos.media_assets.by_ids(done.output_asset_ids))[0]
    return asset


async def test_generated_audio_duration_is_probed_off_thread_outside_transaction(tmp_path):
    w = await make_world(tmp_path)
    data = wav_bytes(0.5)
    loop_thread = threading.get_ident()
    calls = []

    class Probe:
        def probe(self, content):
            calls.append((threading.get_ident(), write_transaction.get(), content))
            return w.audio.probe(content)

    output = GeneratedBlob(data=data, mime="audio/wav")
    asset = await _generate(w, output, Probe())
    assert asset.duration_ms == 500 and asset.mime == "audio/wav"
    assert w.blobs.read(asset.blob_ref) == data
    assert output.duration_ms is None  # Asset enrichment does not mutate provider usage/output.
    assert len(calls) == 1 and calls[0][0] != loop_thread and not calls[0][1] and calls[0][2] == data


@pytest.mark.parametrize("duration", [0, 789])
async def test_provider_duration_is_preserved_without_probe(tmp_path, duration):
    w = await make_world(tmp_path)

    class Probe:
        def probe(self, data):
            pytest.fail("An existing provider duration must not be replaced by a local estimate")

    output = GeneratedBlob(data=wav_bytes(), mime="audio/wav", duration_ms=duration)
    asset = await _generate(w, output, Probe())
    assert asset.duration_ms == duration


@pytest.mark.parametrize("raises", [False, True])
async def test_missing_duration_does_not_discard_delivered_audio_or_usage(tmp_path, raises):
    w = await make_world(tmp_path)
    data = wav_bytes()

    class Probe:
        def probe(self, content):
            if raises:
                raise ValueError("duration unavailable")
            return "audio/wav", None

    asset = await _generate(w, GeneratedBlob(data=data, mime="audio/wav"), Probe())
    assert asset.duration_ms is None
    assert w.blobs.read(asset.blob_ref) == data
    assert asset.provenance.kind == "generated"


async def test_generated_image_does_not_invoke_audio_probe(tmp_path):
    w = await make_world(tmp_path)

    class Probe:
        def probe(self, content):
            pytest.fail("Image generation must not invoke an audio probe")

    asset = await _generate(w, GeneratedBlob(data=png_bytes(), mime="image/png"), Probe(), purpose="scene")
    assert asset.kind == "image" and asset.duration_ms is None
