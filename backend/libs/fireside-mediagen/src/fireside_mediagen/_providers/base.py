"""生成适配器协议与公共工具（魔数判 mime、进度回调、图像尺寸）。

适配器全异步：``generate`` / ``ping`` / ``aclose`` 是协程；``list_models`` 只读本地文件（ComfyUI 模板），
由目录在线程里调用。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from fireside_llm.errors import ProviderRejected
from fireside_llm.models.spec import Availability

from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

ProgressFn = Callable[[Progress], None]
KeyFn = Callable[[], str | None]


@dataclass(frozen=True, kw_only=True)
class AdapterOutput:
    blobs: list[GeneratedBlob]
    filtered: int = 0
    cost_usd_micros: int | None = None  # 提供方返回的实际费用；None 时按目录估算，0 为明确零费用。
    meta: Mapping[str, Any] = field(default_factory=dict)  # 提供方原样透传的元数据（开放形状）


class MediaGenerationCancelled(asyncio.CancelledError):
    """产物已交付但后续工作取消；传播取消，同时保留账本所需的交付量。"""

    def __init__(self, output: AdapterOutput) -> None:
        super().__init__()
        self.output = output


class MediaResponseRejected(ProviderRejected):
    """已返回响应但产物不可用；保留实报费用供网关写账本，不携带原始响应。"""

    def __init__(
        self,
        provider: str,
        message: str = "",
        *,
        status: int | None = None,
        reason: str = "invalid_response",
        cost_usd_micros: int | None = None,
        output: AdapterOutput | None = None,
    ) -> None:
        super().__init__(provider, message, status=status, reason=reason)
        self.cost_usd_micros = cost_usd_micros
        self.output = output


class MediaAdapter(Protocol):
    name: str

    async def generate(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        count: int,
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput: ...

    async def ping(self) -> Availability: ...

    def list_models(self) -> list[MediaModelSpec]: ...

    async def aclose(self) -> None: ...


def sniff_mime(data: bytes) -> str | None:
    """按魔数判 mime（白名单：png / jpeg / webp / gif / wav / mpeg / ogg / flac）。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.startswith(b"ID3") or (len(data) > 1 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return "audio/mpeg"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data.startswith(b"fLaC"):
        return "audio/flac"
    return None


def emit(on_progress: ProgressFn | None, progress: Progress) -> None:
    if on_progress is None:
        return
    try:
        on_progress(progress)
    except Exception:  # noqa: BLE001 - 回调异常不影响生成
        logger.exception("progress callback raised; ignored")


def image_dims(data: bytes) -> tuple[int | None, int | None]:
    """同步版（Pillow 解码头部）；事件循环里用 ``probe_image_dims``。"""
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            return im.width, im.height
    except Exception:  # noqa: BLE001
        return None, None


async def probe_image_dims(data: bytes) -> tuple[int | None, int | None]:
    """Pillow 是阻塞调用：放到线程里。"""
    return await asyncio.to_thread(image_dims, data)
