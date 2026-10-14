"""共享夹具：真实格式的音频 / 图像字节（适配器按魔数复核 mime）；网关级测试的 env / gateway 工厂。"""

from __future__ import annotations

import io
import math
import struct
import wave

import pytest
from fireside_llm import InMemorySecretsStore, UsageQuery
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from fireside_mediagen import MediagenConfig, build_media_gateway
from fireside_mediagen.testing import MediaTestControl
from fireside_store.orm.transaction import transaction_scope
from fireside_store.testing import make_env


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.delenv("FIRESIDE_MODEL", raising=False)
    MediaTestControl.reset()
    TestProviderControl.reset()
    token = llm_call_count.set(0)
    yield
    MediaTestControl.reset()
    TestProviderControl.reset()
    llm_call_count.reset(token)


@pytest.fixture
async def menv(tmp_path):
    env = await make_env(tmp_path)

    class MEnv:
        repos = env.repos
        clock = env.clock

        async def rows(self, **filters):
            return await self.repos.usage.list(UsageQuery(**filters), limit=1000)

    yield MEnv()
    await env.db.dispose()


@pytest.fixture
def make_media(menv):
    def _make(config: MediagenConfig | None = None, *, secrets=None, transport=None, sleep=None):
        return build_media_gateway(
            config or MediagenConfig(),
            repos=menv.repos,
            transaction=transaction_scope,
            clock=menv.clock,
            secrets=secrets or InMemorySecretsStore(),
            transport=transport,
            sleep=sleep or (lambda s: None),
        )

    return _make


@pytest.fixture
def wav_bytes() -> bytes:
    """标准库 wave 造真的 0.5 秒单声道 PCM 正弦 WAV。"""
    out = io.BytesIO()
    rate = 8000
    with wave.open(out, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(
            b"".join(struct.pack("<h", int(1000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(4000))
        )
    return out.getvalue()


@pytest.fixture
def mp3_bytes() -> bytes:
    """带 ID3 头的字节串（sniff_mime 判 audio/mpeg）；适配器层测试不解码。"""
    return b"ID3\x04\x00\x00\x00\x00\x00\x21" + b"\x00" * 64


@pytest.fixture
def png_bytes() -> bytes:
    """Pillow 造真的 1x1 PNG。"""
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (1, 1), (255, 0, 0)).save(out, format="PNG")
    return out.getvalue()
