"""离线、确定性的 ``test`` 生成提供方（18-mediagen.md §4.8）。

- image：Pillow 生成 PNG：背景色相 = sha256(prompt) % 360，中央绘制用途与提示词前 24 字，尺寸按 ``options.size``；
- audio：stdlib ``wave`` 生成 WAV：正弦波频率 = 220 + sha256(prompt) % 440 Hz，
  时长 = ``options.duration_s``（缺省 5 s）；
- 配音（``options.voice`` 存在，即 ``test:speech``）：音高由声音 / 风格说明决定，时长随字数与语速变化，
  按字数起伏，便于在开发环境里区分角色与连播；
- 同提示同输出；用量按产出计，价格 0。
"""

from __future__ import annotations

import asyncio
import colorsys
import hashlib
import io
import logging
import math
import struct
import wave
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_llm.models.spec import Availability

from fireside_mediagen._providers.base import AdapterOutput, ProgressFn, emit
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.options import parse_size
from fireside_mediagen.purposes import MODALITY_OF, MediaPurpose, Modality, as_media_purpose
from fireside_mediagen.testing import MediaTestControl
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

SAMPLE_RATE = 8000


def _h(text: str) -> int:
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def render_png(purpose: str, prompt: str, size: tuple[int, int], index: int = 0, seed: int | None = None) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    hue = ((_h(prompt) + (seed or 0)) % 360 + index * 37) % 360
    r, g, b = colorsys.hsv_to_rgb(hue / 360, 0.45, 0.85)
    img = Image.new("RGB", size, (int(r * 255), int(g * 255), int(b * 255)))
    draw = ImageDraw.Draw(img)
    label = f"{purpose}\n{prompt[:24]}"
    try:
        font = ImageFont.load_default()
        draw.multiline_text(
            (size[0] // 2, size[1] // 2), label, fill=(20, 20, 20), font=font, anchor="mm", align="center"
        )
    except Exception:  # noqa: BLE001 - 字体不含 CJK 字形等：退回 ASCII 标签
        ascii_label = f"{purpose}\n{prompt.encode('ascii', 'replace').decode()[:24]}"
        try:
            draw.multiline_text((4, 4), ascii_label, fill=(20, 20, 20))
        except Exception:  # noqa: BLE001
            logger.debug("test image label could not be drawn")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def render_wav(prompt: str, duration_s: float, index: int = 0, seed: int | None = None) -> bytes:
    freq = 220 + ((_h(prompt) + (seed or 0)) % 440) + index * 5
    n = max(1, int(SAMPLE_RATE * duration_s))
    frames = b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * freq * i / SAMPLE_RATE))) for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(frames)
    return buf.getvalue()


#: test:speech 的声音 → 基准音高（Hz）；未知声音按名字散列
_VOICE_PITCH: Mapping[str, int] = {
    "narrator": 196,
    "alto": 262,
    "soprano": 330,
    "tenor": 175,
    "baritone": 139,
    "bass": 110,
}


def speech_duration_s(text: str, speed: float) -> float:
    """约每秒 6 字；语速越快越短。"""
    return min(30.0, max(0.4, len(text.strip()) / 6 / max(0.25, speed)))


def render_speech_wav(text: str, *, voice: str, speed: float, instructions: str | None, seed: int | None) -> bytes:
    pitch = _VOICE_PITCH.get(voice, 120 + _h(voice) % 240) + (_h(instructions) % 40 if instructions else 0)
    pitch += (seed or 0) % 7
    duration = speech_duration_s(text, speed)
    syllables_per_s = 6 * max(0.25, speed)
    n = max(1, int(SAMPLE_RATE * duration))
    frames = b"".join(
        struct.pack(
            "<h",
            int(
                10000
                * abs(math.sin(math.pi * syllables_per_s * i / SAMPLE_RATE))
                * math.sin(2 * math.pi * pitch * i / SAMPLE_RATE)
            ),
        )
        for i in range(n)
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(frames)
    return buf.getvalue()


class MediaTestAdapter:
    __test__ = False
    name = "test"

    async def generate(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        count: int,
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput:
        MediaTestControl.check_allowed()
        purpose = as_media_purpose(req.purpose)
        inj = MediaTestControl._next_call(purpose=purpose.value, model=spec.id, count=count, job_id=req.ctx.job_id)
        n = inj.n
        logger.debug("media test provider call #%d purpose=%s count=%d", n, purpose, count)
        emit(on_progress, Progress(stage="submitted", done=0, total=count))
        if inj.latency_ms:
            await asyncio.sleep(inj.latency_ms / 1000)
        if inj.cancel:
            raise DomainError(ErrorCode.E_CANCELLED, "生成已取消（测试注入）", {"call": n})
        if inj.reject:
            raise ProviderRejected(self.name, "injected content_policy rejection", status=400, reason="content_policy")
        if inj.fail:
            code = inj.fail
            if code == "transient":
                raise ProviderTransient(self.name, "injected transient failure", status=503)
            if code == "rejected":
                raise ProviderRejected(self.name, "injected rejection", status=400)
            raise ProviderUnavailable(self.name, "injected unavailability", reason="unreachable")
        keep = count if inj.keep is None else max(0, min(count, inj.keep))
        emit(on_progress, Progress(stage="rendering", done=0, total=count))
        blobs: list[GeneratedBlob] = []
        seed = req.prompt.seed
        for i in range(keep):
            if MODALITY_OF[purpose] == Modality.image:
                w, h = parse_size(options.get("size"), (512, 512))
                data = await asyncio.to_thread(render_png, purpose.value, req.prompt.text, (w, h), i, seed)
                blobs.append(
                    GeneratedBlob(data=data, mime="image/png", width=w, height=h, seed=seed, provider_meta={"index": i})
                )
            elif purpose == MediaPurpose.voice and isinstance(options.get("voice"), str):
                voice = str(options["voice"])
                speed = float(options.get("speed") or 1.0)
                instructions = options.get("instructions")
                data = await asyncio.to_thread(
                    render_speech_wav,
                    req.prompt.text,
                    voice=voice,
                    speed=speed,
                    instructions=instructions if isinstance(instructions, str) else None,
                    seed=(seed or 0) + i,
                )
                blobs.append(
                    GeneratedBlob(
                        data=data,
                        mime="audio/wav",
                        duration_ms=int(speech_duration_s(req.prompt.text, speed) * 1000),
                        seed=seed,
                        provider_meta={"index": i, "voice": voice},
                    )
                )
            else:
                dur = float(options.get("duration_s") or 5)
                data = await asyncio.to_thread(render_wav, req.prompt.text, dur, i, seed)
                blobs.append(
                    GeneratedBlob(
                        data=data, mime="audio/wav", duration_ms=int(dur * 1000), seed=seed, provider_meta={"index": i}
                    )
                )
            emit(on_progress, Progress(stage="downloading", done=i + 1, total=count))
        logger.debug("media test provider call #%d produced %d of %d output(s)", n, keep, count)
        return AdapterOutput(blobs=blobs, filtered=count - keep)

    async def ping(self) -> Availability:
        return Availability(ok=True, latency_ms=0, detail="ok", checked_at=datetime.now(UTC))

    def list_models(self) -> list[MediaModelSpec]:
        return []

    async def aclose(self) -> None:
        return None
