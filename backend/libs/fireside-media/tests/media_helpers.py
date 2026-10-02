"""fireside-media 测试共用：环境、图像 / 音频字节、假网关。"""

from __future__ import annotations

import io
import math
import struct
import wave
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from PIL import Image

from fireside_kernel.errors import DomainError
from fireside_store.files.blobs import LocalFsBlobStore
from fireside_store.files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_store.testing import make_env, seed


def png_bytes(color=(200, 40, 40), size=(64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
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
    env: Any
    s: Any
    blobs: LocalFsBlobStore
    probe: PillowImageProbe = field(default_factory=PillowImageProbe)
    audio: SimpleAudioProbe = field(default_factory=SimpleAudioProbe)


def make_world(tmp_path, *, open_act: bool = True) -> World:
    env = make_env()
    s = seed(env, open_act=open_act)
    return World(env=env, s=s, blobs=LocalFsBlobStore(tmp_path / "blobs"))


class FakeMediaGateway:
    """离线替身：按 prompt 生成确定性 PNG；记录请求。"""

    def __init__(
        self, *, fail: DomainError | None = None, outputs: int | None = None, on_generate=None, capabilities=frozenset()
    ) -> None:
        self.calls: list[Any] = []
        self.fail = fail
        self.outputs = outputs
        self.on_generate = on_generate
        self.capabilities = capabilities

    def resolve_model(self, purpose, ctx):
        return SimpleNamespace(id="test:image", capabilities=self.capabilities)

    def generate(self, req, *, on_progress=None, timeout_s=None):
        self.calls.append(req)
        if on_progress:
            for i in range(3):
                on_progress(SimpleNamespace(stage="rendering", done=i, total=req.count, eta_s=None))
        if self.on_generate:
            self.on_generate(req)
        if self.fail:
            raise self.fail
        n = req.count if self.outputs is None else self.outputs
        h = abs(hash(req.prompt.text)) % 255
        outs = tuple(
            SimpleNamespace(
                data=png_bytes((h, i * 40 % 255, 90)),
                mime="image/png",
                width=64,
                height=48,
                duration_ms=None,
                seed=100 + i,
                provider_meta={},
            )
            for i in range(n)
        )
        usage = SimpleNamespace(
            units=n, unit="image", cost_usd_micros=0, cost_unknown=False, model="test:image", latency_ms=5
        )
        return SimpleNamespace(outputs=outs, usage=usage)


class FakeQuoter:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def quote(self, purpose, options, count, ctx):
        self.calls.append((purpose, dict(options), count, ctx))
        line = {
            "purpose": str(purpose),
            "model": ctx.model_override or "test:image",
            "count": count,
            "unit": "image",
            "units": count,
            "est_usd_micros": 0,
            "cost_unknown": False,
        }
        return {"lines": [line], "total_usd_micros": 0, "cost_unknown": False}


class FakeTextGateway:
    def __init__(self, *, forbid: bool = False) -> None:
        self.calls: list[tuple] = []
        self.forbid = forbid

    def call(self, purpose, messages, *, ctx, output_schema=None, max_tokens=None, temperature=None, timeout_s=None):
        if self.forbid:
            raise AssertionError("model call forbidden")
        self.calls.append((purpose, messages, ctx))
        text = "润色后：" + messages[-1].content.split("原描述：", 1)[-1]
        return (output_schema(text=text) if output_schema else text), SimpleNamespace(tokens_in=1, tokens_out=1)
