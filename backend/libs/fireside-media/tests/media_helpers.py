"""fireside-media 测试共用：环境、图像 / 音频字节、假网关。"""

from __future__ import annotations

import inspect
import io
import math
import struct
import wave
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from PIL import Image

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobStore
from fireside_kernel.errors import DomainError
from fireside_media import (
    GenerationService,
    MediaAssetService,
    MediaBindingService,
    MediaCommonService,
    MediaComposeService,
    MediaConfig,
    MediaGcService,
    MediaRestoreService,
    StylePresetService,
)
from fireside_media.domain.ports import AudioProbe, ImageProbe, MediaGateway, MediaQuoteEstimator, TextGateway
from fireside_store.files.blobs import LocalFsBlobStore
from fireside_store.files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_store.orm.session import get_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_store.testing import make_env, seed
from fireside_world.application import EntityService, FactService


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

    async def generate(self, req, on_progress=None, *, timeout_s=None):
        self.calls.append(req)
        if on_progress:
            for i in range(3):
                on_progress(SimpleNamespace(stage="rendering", done=i, total=req.count, eta_s=None))
        if self.on_generate:
            r = self.on_generate(req)
            if inspect.isawaitable(r):
                await r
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
        self.character_counts: list[int | None] = []

    async def quote(self, purpose, options, count, ctx, *, characters=None):
        self.calls.append((purpose, dict(options), count, ctx))
        self.character_counts.append(characters)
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

    async def call(
        self, purpose, messages, *, ctx, output_schema=None, max_tokens=None, temperature=None, timeout_s=None
    ):
        if self.forbid:
            raise AssertionError("model call forbidden")
        self.calls.append((purpose, messages, ctx))
        text = "润色后：" + messages[-1].content.split("原描述：", 1)[-1]
        return (output_schema(text=text) if output_schema else text), SimpleNamespace(tokens_in=1, tokens_out=1)


@dataclass
class World:
    """一个测试世界：环境 + 种子 + 从容器取好的 Service（BlobStore / 探测器 / 网关替身已绑定）。"""

    env: Any
    s: Any
    blobs: LocalFsBlobStore
    probe: PillowImageProbe
    audio: SimpleAudioProbe
    gateway: FakeMediaGateway
    quoter: FakeQuoter
    text_gateway: FakeTextGateway
    assets: MediaAssetService
    bindings: MediaBindingService
    common: MediaCommonService
    compose: MediaComposeService
    gc: MediaGcService
    gen: GenerationService
    restore: MediaRestoreService
    styles: StylePresetService
    entities: EntityService
    facts: FactService
    transaction: Any = transaction_scope

    @property
    def repos(self):
        return self.env.repos

    async def build[S: BaseService](self, cls: type[S], **deps: object) -> S:
        """另造一个 Service 实例，顶替部分依赖（换网关替身、换配置）；不进容器缓存。"""
        return await cls.construct(self.env.container, **deps)


#: 本测试里建过的库（conftest 的自动夹具在测试结束时 dispose，避免事件循环关闭后连接线程还在回调）
CREATED_ENVS: list[Any] = []


async def make_world(tmp_path, *, open_act: bool = True, config: MediaConfig | None = None) -> World:
    tmp_path.mkdir(parents=True, exist_ok=True)
    env = await make_env(tmp_path)
    CREATED_ENVS.append(env)
    s = await seed(env, open_act=open_act)
    blobs = LocalFsBlobStore(tmp_path / "blobs")
    probe, audio = PillowImageProbe(), SimpleAudioProbe()
    gateway, quoter, text_gateway = FakeMediaGateway(), FakeQuoter(), FakeTextGateway()
    c = env.container
    c.bind_instance(BlobStore, blobs)
    c.bind_instance(ImageProbe, probe)
    c.bind_instance(AudioProbe, audio)
    c.bind_instance(MediaConfig, config or MediaConfig())
    c.bind_instance(MediaGateway, gateway)
    c.bind_instance(MediaQuoteEstimator, quoter)
    c.bind_instance(TextGateway, text_gateway)
    return World(
        env=env,
        s=s,
        blobs=blobs,
        probe=probe,
        audio=audio,
        gateway=gateway,
        quoter=quoter,
        text_gateway=text_gateway,
        assets=await env.load(MediaAssetService),
        bindings=await env.load(MediaBindingService),
        common=await env.load(MediaCommonService),
        compose=await env.load(MediaComposeService),
        gc=await env.load(MediaGcService),
        gen=await env.load(GenerationService),
        restore=await env.load(MediaRestoreService),
        styles=await env.load(StylePresetService),
        entities=await env.load(EntityService),
        facts=await env.load(FactService),
    )


async def fetch_all(sql: str) -> list[tuple]:
    """直接读表（只给"领域层没碰这些行"这类断言用）。"""
    conn = await get_current_session().connection()
    return [tuple(r) for r in (await conn.exec_driver_sql(sql)).fetchall()]
