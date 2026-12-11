"""Fixtures for media storage and image and audio data."""

from __future__ import annotations

import io
import math
import random
import struct
import wave
from dataclasses import dataclass
from typing import Any

import pytest
from PIL import Image

from fireside_files.blobs import LocalFsBlobStore
from fireside_files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobStore
from fireside_media.service.assets import MediaAssetService
from fireside_media.config import MediaConfig
from fireside_media.service.gc import MediaGcService
from fireside_media.service.images import MediaImageService
from fireside_media.probes import AudioProbe, ImageProbe
from fireside_store.orm.transaction import transaction_scope
from tests.support.env import make_env, seed
from fireside_authoring.service.entities import EntityService


def png_bytes(color=(200, 40, 40), size=(64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def noise_image(size=(768, 1024), seed=7) -> Image.Image:
    """An image that compresses poorly, like a painted master."""
    return Image.frombytes("RGB", size, random.Random(seed).randbytes(size[0] * size[1] * 3))


def encoded(im: Image.Image, fmt: str, **options) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format=fmt, **options)
    return buf.getvalue()


def jpeg_with_exif(color=(10, 120, 200), size=(80, 60)) -> bytes:
    im = Image.new("RGB", size, color)
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"  # Make
    exif[0x0110] = "Model-X"
    gps = {1: "N", 2: (30.0, 15.0, 0.0), 3: "E", 4: (120.0, 10.0, 0.0)}
    exif[0x8825] = gps
    buf = io.BytesIO()
    im.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def wav_bytes(seconds: float = 0.5, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(seconds * rate))
        )
        w.writeframes(frames)
    return buf.getvalue()


@dataclass
class World:
    """Seed a workspace with the media store and probe registered."""

    env: Any
    s: Any
    blobs: LocalFsBlobStore
    assets: MediaAssetService
    gc: MediaGcService
    entities: EntityService
    images: MediaImageService
    transaction: Any = transaction_scope

    async def build[S: BaseService](self, cls: type[S], **deps: object) -> S:
        """Build a service with replacement dependencies outside the container cache."""
        return await cls.construct(self.env.container, **deps)


_created_envs: list[Any] = []


@pytest.fixture(autouse=True)
async def dispose_media_envs():
    yield
    while _created_envs:
        await _created_envs.pop().db.dispose()


async def make_world(tmp_path, *, config: MediaConfig | None = None) -> World:
    tmp_path.mkdir(parents=True, exist_ok=True)
    env = await make_env(tmp_path)
    _created_envs.append(env)
    s = await seed(env)
    blobs = LocalFsBlobStore(tmp_path / "blobs")
    c = env.container
    c.bind_instance(BlobStore, blobs)
    c.bind_instance(ImageProbe, PillowImageProbe())
    c.bind_instance(AudioProbe, SimpleAudioProbe())
    c.bind_instance(MediaConfig, config or MediaConfig())
    return World(
        env=env,
        s=s,
        blobs=blobs,
        assets=await env.load(MediaAssetService),
        gc=await env.load(MediaGcService),
        entities=await env.load(EntityService),
        images=await env.load(MediaImageService),
    )
