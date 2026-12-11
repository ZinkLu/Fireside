"""Image renditions by content digest: address checks, face boxes, sizes and encoding once."""

from __future__ import annotations

import asyncio
import io
import threading
import time

import pytest
from PIL import Image

from fireside_files.probes import PillowImageProbe
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_media.service.images import MediaImageService
from fireside_media.variants import default_focus, image_view, parse_variant, portrait_frame
from fireside_models.media import FaceFocus, StageFrame

from tests.support.media import make_world, png_bytes, wav_bytes


async def _upload(w, data, **kw):
    async with w.env.write():
        return (await w.assets.upload_asset(world_id=kw.pop("world_id", w.s.world_id), data=data, **kw)).asset


async def _focus(w, asset_id, focus):
    async with w.env.write():
        return await w.assets.update_asset_meta(asset_id, {"focus": focus})


async def _resolve(w, key, variant):
    async with w.env.read():
        return await w.images.resolve(key, variant)


async def _refused(w, key, variant) -> ErrorCode:
    with pytest.raises(DomainError) as exc:
        await _resolve(w, key, variant)
    return exc.value.code


def test_variant_names_and_default_box():
    assert [parse_variant(name).max_px for name in ("thumb", "medium", "wide", "face-0-12-30")] == [
        256,
        1024,
        1600,
        256,
    ]
    assert parse_variant("face-0-12-30").box == FaceFocus(x=0, y=12, s=30)
    for name in ("huge", "Thumb", "face-01-2-3", "face-1-2-0", "face-1-2", "face-1-2-3-4", "face-123456-1-1", ""):
        with pytest.raises(DomainError) as exc:
            parse_variant(name)
        assert exc.value.code == ErrorCode.E_VALIDATION
    assert default_focus(1536, 2048) == FaceFocus(x=384, y=122, s=768)
    assert default_focus(2000, 500) == FaceFocus(x=750, y=0, s=500)
    assert default_focus(1, 1) == FaceFocus(x=0, y=0, s=1)


async def test_renditions_have_fixed_sizes_and_are_stored(tmp_path):
    w = await make_world(tmp_path)
    a = await _upload(w, png_bytes(size=(3000, 2000)))
    view = image_view(a)
    assert view is not None and (view.key, view.width, view.height) == (a.blob_ref, 3000, 2000)
    assert view.face == "face-750-120-1500"
    for variant, size in (("thumb", 256), ("medium", 1024), ("wide", 1600), (view.face, 256)):
        spec = await _resolve(w, a.blob_ref, variant)
        data = await w.images.render(a.blob_ref, spec)
        with Image.open(io.BytesIO(data)) as out:
            assert out.format == "WEBP" and max(out.size) == size
            assert out.size == (256, 256) if variant == view.face else abs(out.width / out.height - 1.5) < 0.01
        assert w.blobs.open_derived(a.blob_ref, variant) == data


async def test_addresses_must_name_an_image_and_a_known_variant(tmp_path):
    w = await make_world(tmp_path)
    image = await _upload(w, png_bytes(size=(600, 400)))
    audio = await _upload(w, wav_bytes(), role="ambience")
    for key, variant in (
        (image.blob_ref, "huge"),
        (image.blob_ref, "face-01-2-3"),
        ("not-a-digest", "thumb"),
        (image.blob_ref.upper(), "thumb"),
    ):
        assert await _refused(w, key, variant) == ErrorCode.E_VALIDATION
    for key, variant in (("0" * 64, "thumb"), (audio.blob_ref, "thumb"), (image.blob_ref, "face-0-0-10")):
        assert await _refused(w, key, variant) == ErrorCode.E_NOT_FOUND
    async with w.env.write():
        await w.assets.archive_asset(image.id)
    assert (await _resolve(w, image.blob_ref, "thumb")).name == "thumb", "Archived images stay visible where used"
    async with w.env.write():
        await w.assets.purge_asset(image.id)
    assert await _refused(w, image.blob_ref, "thumb") == ErrorCode.E_NOT_FOUND


async def test_face_address_follows_the_current_box(tmp_path):
    w = await make_world(tmp_path)
    a = await _upload(w, png_bytes(size=(1536, 2048)))
    default = image_view(a).face
    assert default == "face-384-122-768"
    first = await _focus(w, a.id, {"x": 100, "y": 200, "s": 300})
    assert first.focus == FaceFocus(x=100, y=200, s=300) and image_view(first).face == "face-100-200-300"
    assert (await _resolve(w, a.blob_ref, "face-100-200-300")).box == first.focus
    assert (await _resolve(w, a.blob_ref, default)).name == default, "The default box stays addressable"
    moved = await _focus(w, a.id, {"x": 0, "y": 0, "s": 512})
    assert image_view(moved).face == "face-0-0-512"
    assert await _refused(w, a.blob_ref, "face-100-200-300") == ErrorCode.E_NOT_FOUND
    async with w.env.read():
        assert (await w.assets.get_asset(a.id)).focus == FaceFocus(x=0, y=0, s=512)
    cleared = await _focus(w, a.id, None)
    assert cleared.focus is None and image_view(cleared).face == default
    assert await _refused(w, a.blob_ref, "face-0-0-512") == ErrorCode.E_NOT_FOUND
    for bad in ({"x": 1500, "y": 0, "s": 100}, {"x": 0, "y": 0, "s": 0}, {"x": -1, "y": 0, "s": 10}, {"x": 1}):
        with pytest.raises(DomainError) as exc:
            await _focus(w, a.id, bad)
        assert exc.value.code == ErrorCode.E_VALIDATION
    audio = await _upload(w, wav_bytes(), role="ambience")
    with pytest.raises(DomainError) as exc:
        await _focus(w, audio.id, {"x": 0, "y": 0, "s": 1})
    assert exc.value.code == ErrorCode.E_VALIDATION


async def test_every_asset_sharing_the_content_contributes_its_box(tmp_path):
    w = await make_world(tmp_path)
    data = png_bytes(size=(400, 400))
    world_copy = await _upload(w, data)
    global_copy = await _upload(w, data, world_id=None)
    assert world_copy.id != global_copy.id and world_copy.blob_ref == global_copy.blob_ref
    await _focus(w, world_copy.id, {"x": 10, "y": 10, "s": 100})
    await _focus(w, global_copy.id, {"x": 50, "y": 60, "s": 70})
    for variant in ("face-10-10-100", "face-50-60-70", "face-100-24-200"):
        assert (await _resolve(w, world_copy.blob_ref, variant)).name == variant


async def test_stage_rendition_uses_the_original_and_checks_every_reference(tmp_path):
    w = await make_world(tmp_path)
    data = png_bytes(size=(600, 800))
    portrait = await _upload(w, data, role="portrait", focus=FaceFocus(x=250, y=40, s=100))
    scene = await _upload(w, data, world_id=None, role="scene", focus=FaceFocus(x=450, y=500, s=60))
    auto = StageFrame(x=175, y=15, width=250, height=300)
    assert image_view(portrait).portrait_frame == auto
    for detail in (None, FaceFocus(x=10, y=10, s=5), FaceFocus(x=110, y=650, s=100)):
        assert portrait_frame(600, 800, detail) is None
    assert image_view(scene).stage_frame is None and image_view(scene).portrait_frame is None
    manual = StageFrame(x=200, y=300, width=320, height=170)
    async with w.env.write():
        edited = await w.assets.update_asset_meta(scene.id, {"stage_frame": manual.model_dump()})
    assert edited.focus == scene.focus and image_view(edited).stage_frame == manual
    for name, box in (("stage-175-15-250-300", auto), ("stage-200-300-320-170", manual)):
        spec = await _resolve(w, portrait.blob_ref, name)
        assert spec.box == box
        with Image.open(io.BytesIO(await w.images.render(scene.blob_ref, spec))) as rendered:
            assert rendered.size == (box.width, box.height)
    assert await _refused(w, scene.blob_ref, "stage-0-0-20-30") == ErrorCode.E_NOT_FOUND
    for value in ({"x": 0, "y": 0, "width": 999, "height": 20}, {"x": -1}, {"s": 12}):
        async with w.env.write():
            with pytest.raises(DomainError):
                await w.assets.update_asset_meta(scene.id, {"stage_frame": value})
    async with w.env.write():
        restored = await w.assets.update_asset_meta(scene.id, {"stage_frame": None})
    assert restored.stage_frame is None and restored.focus == scene.focus
    assert await _refused(w, scene.blob_ref, "stage-200-300-320-170") == ErrorCode.E_NOT_FOUND
    assert (await _resolve(w, portrait.blob_ref, "stage-175-15-250-300")).box == auto


class CountingProbe(PillowImageProbe):
    """Count encodes and hold each one long enough for other requests to arrive."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0
        self._lock = threading.Lock()

    def thumbnail(self, data, max_px, **options):
        with self._lock:
            self.calls += 1
        time.sleep(0.05)
        return super().thumbnail(data, max_px, **options)


async def test_concurrent_requests_encode_each_rendition_once(tmp_path):
    w = await make_world(tmp_path)
    a = await _upload(w, png_bytes(size=(800, 600)))
    probe = CountingProbe()
    images = await w.build(MediaImageService, image_probe=probe)
    medium = parse_variant("medium")
    results = await asyncio.gather(*(images.render(a.blob_ref, medium) for _ in range(8)))
    assert probe.calls == 1 and len(set(results)) == 1
    assert w.blobs.open_derived(a.blob_ref, "medium") == results[0]
    assert await images.render(a.blob_ref, medium) == results[0]
    assert probe.calls == 1, "Later requests read the stored rendition"
    wide = parse_variant("wide")
    abandoned = asyncio.create_task(images.render(a.blob_ref, wide))
    waiting = asyncio.create_task(images.render(a.blob_ref, wide))
    await asyncio.sleep(0.01)
    abandoned.cancel()
    assert len(await waiting) > 0 and probe.calls == 2, "A cancelled request does not cancel the shared encode"
    w.blobs.clear_derived()
    await asyncio.gather(*(images.render(a.blob_ref, medium) for _ in range(4)))
    assert probe.calls == 3


async def test_views_describe_only_images(tmp_path):
    w = await make_world(tmp_path)
    image = await _upload(w, png_bytes(size=(200, 100)))
    audio = await _upload(w, wav_bytes(), role="ambience")
    async with w.env.read():
        views = await w.images.views([image.id, audio.id, "med_01J00000000000000000000000"])
    assert views == {image.id: image_view(image)}
    assert views[image.id].face == "face-50-0-100", "A wide image gets the tallest square that fits"
