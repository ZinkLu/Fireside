"""OpenRouter 图片与语音共用端点 / 密钥；语音返回原始 MP3，费用可单次补查生成记录。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, override

from fireside_llm.errors import ProviderFailure, ProviderRejected
from fireside_llm.http import raise_for_status

from fireside_mediagen._providers.base import (
    AdapterOutput,
    MediaGenerationCancelled,
    MediaResponseRejected,
    ProgressFn,
    emit,
    sniff_mime,
)
from fireside_mediagen._providers.http import aguarded
from fireside_mediagen._providers.openrouter_images import OpenRouterImagesAdapter, _cost_usd_micros
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.purposes import Modality
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)


class OpenRouterAdapter(OpenRouterImagesAdapter):
    """图片保持原适配器行为；speech 不支持图片端点的 provider 路由字段。"""

    async def _generation_cost(self, generation_id: str, headers: Mapping[str, str], timeout_s: float) -> int | None:
        try:
            response = await aguarded(
                self.name,
                lambda: self.client.get(
                    "generation",
                    params={"id": generation_id},
                    headers={**headers, "accept": "application/json"},
                    timeout=timeout_s,
                ),
            )
            raise_for_status(response, self.name)
            payload = response.json(parse_float=Decimal)
            data = payload.get("data") if isinstance(payload, Mapping) else None
            if not isinstance(data, Mapping) or data.get("id") != generation_id:
                return None
            return _cost_usd_micros({"cost": data.get("total_cost")})
        except (ProviderFailure, ValueError):
            # Billing can be unavailable or delayed. Never regenerate audio to obtain its receipt.
            logger.info("openrouter speech generation cost unavailable; using catalog estimate")
            return None

    @override
    async def generate(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        count: int,
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput:
        if spec.modality != Modality.audio:
            return await super().generate(spec, req, options, count, on_progress, timeout_s)
        if "text_to_speech" not in spec.capabilities:
            raise ProviderRejected(self.name, "unsupported audio capability", reason="request")
        voice = options.get("voice")
        if count != 1 or not req.prompt.text.strip() or not isinstance(voice, str) or not voice.strip():
            raise ProviderRejected(self.name, "speech requires text, voice, and one output", reason="request")
        if options.get("response_format", "mp3") != "mp3":
            raise ProviderRejected(self.name, "unsupported speech output format", reason="request")
        headers = {**self._auth(), "accept": "audio/mpeg"}
        payload: dict[str, object] = {
            "model": spec.api_model,
            "input": req.prompt.text,
            "voice": voice,
            "response_format": "mp3",
        }
        # 只有目录为该模型声明了这两个选项时才会出现在 options 里（validate_options 裁掉其余键）
        if isinstance(options.get("speed"), int | float):
            payload["speed"] = options["speed"]
        instructions = options.get("instructions")
        if isinstance(instructions, str) and instructions.strip():
            payload["instructions"] = instructions.strip()
        emit(on_progress, Progress(stage="submitted", done=0, total=1))
        response = await aguarded(
            self.name, lambda: self.client.post("audio/speech", json=payload, headers=headers, timeout=timeout_s)
        )
        raise_for_status(response, self.name)
        generation_id = response.headers.get("x-generation-id")
        # Even unusable returned bytes reach the gateway's format check, preserving delivered/billable units.
        data = response.content
        blob = GeneratedBlob(
            data=data,
            mime=sniff_mime(data) or "audio/mpeg",
            provider_meta={
                "generation_id": generation_id,
                "voice": voice,
                "response_format": "mp3",
                "cost_source": "catalog_estimate",
            },
        )
        try:
            cost = await self._generation_cost(generation_id, headers, timeout_s) if generation_id else None
        except asyncio.CancelledError as exc:
            raise MediaGenerationCancelled(AdapterOutput(blobs=[blob])) from exc
        if cost is not None:
            blob = GeneratedBlob(
                data=blob.data, mime=blob.mime, provider_meta={**blob.provider_meta, "cost_source": "generation"}
            )
        output = AdapterOutput(blobs=[blob], cost_usd_micros=cost)
        if sniff_mime(data) != "audio/mpeg":
            raise MediaResponseRejected(self.name, "invalid MP3 response", cost_usd_micros=cost, output=output)
        emit(on_progress, Progress(stage="downloading", done=1, total=1))
        return output
