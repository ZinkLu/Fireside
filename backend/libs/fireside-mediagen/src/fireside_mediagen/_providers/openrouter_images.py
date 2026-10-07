"""OpenRouter 独立 Image API（``POST /api/v1/images``），复用 ``openrouter`` 密钥。

HTTP 错误分类与重试交给公共工具 / 网关；这里只执行一次生成请求。返回图片按实际字节解码，
不从请求选项或提供方声明推断格式与尺寸。``usage.cost`` 是本次总费用（USD）。
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import Any

import httpx
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llm.http import raise_for_status
from fireside_llm.models.spec import Availability
from PIL import Image
from pydantic import BaseModel, ConfigDict, ValidationError

from fireside_mediagen._providers.base import AdapterOutput, KeyFn, MediaResponseRejected, ProgressFn, emit, sniff_mime
from fireside_mediagen._providers.http import aguarded, make_async_client
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

_OPTIONS = (
    "resolution",
    "aspect_ratio",
    "size",
    "quality",
    "output_format",
    "background",
    "output_compression",
    "seed",
)


class _ImageOutput(BaseModel):
    model_config = ConfigDict(frozen=True)
    b64_json: str
    media_type: str | None = None


class _ImageResponse(BaseModel):
    model_config = ConfigDict(frozen=True)
    data: list[_ImageOutput]
    usage: dict[str, Any] | None = None  # 提供方原样 usage 元数据（开放形状）


class _KeyResponse(BaseModel):
    model_config = ConfigDict(frozen=True)
    data: dict[str, object]  # 只核对响应形状，不返回或记录账号 / 密钥详情。


def _cost_usd_micros(usage: Mapping[str, Any] | None) -> int | None:
    """无有效实报费用时由网关回退到目录；明确的 0 仍是已知费用。"""
    value = usage.get("cost") if usage is not None else None
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        cost = Decimal(str(value))
        if not cost.is_finite() or cost < 0:
            return None
        return int((cost * Decimal(1_000_000)).to_integral_value(rounding=ROUND_CEILING))
    except (InvalidOperation, ValueError):
        return None


def _image_properties(data: bytes) -> tuple[str, int, int] | None:
    mime = sniff_mime(data)
    if mime is None or not mime.startswith("image/"):
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()  # 仅读头部不足以发现截断的图片。
            return mime, image.width, image.height
    except Exception:  # noqa: BLE001 - 不可信图像解码失败统一归为 invalid_response
        return None


class OpenRouterImagesAdapter:
    name = "openrouter"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.key_fn = key_fn
        self.client = make_async_client(
            endpoint.base_url or "https://openrouter.ai/api/v1", timeout_s=endpoint.timeout_s, transport=transport
        )

    def _auth(self) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
        return {"authorization": f"Bearer {key}"}

    async def generate(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        count: int,
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput:
        headers = self._auth()
        payload: dict[str, Any] = {"model": spec.api_model, "prompt": req.prompt.text, "n": count}
        payload.update({key: options[key] for key in _OPTIONS if key in options})
        if "seed" not in payload and req.prompt.seed is not None:
            payload["seed"] = req.prompt.seed
        provider = spec.meta.get("provider")
        if isinstance(provider, Mapping):
            payload["provider"] = dict(provider)
        if req.references:
            payload["input_references"] = [
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{ref.mime};base64,{base64.b64encode(ref.data).decode('ascii')}"},
                }
                for ref in req.references
            ]
        emit(on_progress, Progress(stage="submitted", done=0, total=count))
        response = await aguarded(
            self.name, lambda: self.client.post("images", json=payload, headers=headers, timeout=timeout_s)
        )
        raise_for_status(response, self.name)
        try:
            response_payload = response.json(parse_float=Decimal)
        except ValueError as exc:
            raise MediaResponseRejected(
                self.name, "invalid image response", status=response.status_code, reason="invalid_response"
            ) from exc
        usage = response_payload.get("usage") if isinstance(response_payload, dict) else None
        cost_usd_micros = _cost_usd_micros(usage) if isinstance(usage, Mapping) else None
        try:
            body = _ImageResponse.model_validate(response_payload)
        except ValidationError as exc:
            raise MediaResponseRejected(
                self.name, "invalid image response", status=response.status_code, cost_usd_micros=cost_usd_micros
            ) from exc
        if not body.data:
            raise MediaResponseRejected(
                self.name,
                "no images returned",
                status=response.status_code,
                reason="empty_output",
                cost_usd_micros=cost_usd_micros,
            )
        blobs: list[GeneratedBlob] = []
        for index, item in enumerate(body.data):
            try:
                raw = base64.b64decode(item.b64_json, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise MediaResponseRejected(
                    self.name, "invalid image encoding", cost_usd_micros=cost_usd_micros
                ) from exc
            properties = await asyncio.to_thread(_image_properties, raw)
            if properties is None:
                raise MediaResponseRejected(
                    self.name, "invalid or unsupported image data", cost_usd_micros=cost_usd_micros
                )
            mime, width, height = properties
            blobs.append(
                GeneratedBlob(
                    data=raw,
                    mime=mime,
                    width=width,
                    height=height,
                    seed=payload.get("seed"),
                    provider_meta={"index": index, "media_type": item.media_type},
                )
            )
            emit(on_progress, Progress(stage="downloading", done=index + 1, total=count))
        logger.info("openrouter images generated: %d output(s) model=%s", len(blobs), spec.api_model)
        return AdapterOutput(
            blobs=blobs,
            filtered=max(0, count - len(blobs)),
            meta={"usage": body.usage},
            cost_usd_micros=cost_usd_micros,
        )

    async def ping(self) -> Availability:
        now = datetime.now(UTC)
        try:
            headers = self._auth()
            start = time.monotonic()
            response = await aguarded(self.name, lambda: self.client.get("key", headers=headers))
            raise_for_status(response, self.name)
            try:
                _KeyResponse.model_validate_json(response.content)
            except ValidationError as exc:
                raise ProviderRejected(self.name, "invalid key probe response", reason="invalid_response") from exc
            return Availability(ok=True, latency_ms=int((time.monotonic() - start) * 1000), detail="ok", checked_at=now)
        except (ProviderUnavailable, ProviderRejected) as exc:
            return Availability(ok=False, detail=exc.reason, checked_at=now)
        except ProviderFailure:
            return Availability(ok=False, detail="unreachable", checked_at=now)

    def list_models(self) -> list[MediaModelSpec]:
        return []

    async def aclose(self) -> None:
        await self.client.aclose()
