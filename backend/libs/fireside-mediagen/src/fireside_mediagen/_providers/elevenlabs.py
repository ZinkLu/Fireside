"""ElevenLabs：音效（``/v1/sound-generation``）与配音（``/v1/text-to-speech/{voice_id}``）。"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderUnavailable
from fireside_llm.http import raise_for_status
from fireside_llm.models.spec import Availability

from fireside_mediagen._providers.base import AdapterOutput, KeyFn, ProgressFn, emit, sniff_mime
from fireside_mediagen._providers.http import aguarded, make_async_client
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)


class ElevenLabsAdapter:
    name = "elevenlabs"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.key_fn = key_fn
        self.client = make_async_client(
            endpoint.base_url or "https://api.elevenlabs.io", timeout_s=endpoint.timeout_s, transport=transport
        )

    def _auth(self) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
        return {"xi-api-key": key, "accept": "audio/mpeg"}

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
        blobs: list[GeneratedBlob] = []
        for i in range(count):
            emit(on_progress, Progress(stage="submitted", done=i, total=count))
            if "text_to_speech" in spec.capabilities:
                voice = options.get("voice_id") or "21m00Tcm4TlvDq8ikWAM"
                body: dict[str, Any] = {"text": req.prompt.text, "model_id": spec.api_model}
                path = f"/v1/text-to-speech/{voice}"
                dur = None
            else:
                body = {"text": req.prompt.text}
                dur = options.get("duration_s")
                if dur is not None:
                    body["duration_seconds"] = dur
                path = "/v1/sound-generation"
            resp = await aguarded(
                self.name, lambda p=path, b=body: self.client.post(p, json=b, headers=headers, timeout=timeout_s)
            )
            raise_for_status(resp, self.name)
            data = resp.content
            blobs.append(
                GeneratedBlob(
                    data=data,
                    mime=sniff_mime(data) or "audio/mpeg",
                    duration_ms=int(float(dur) * 1000) if dur else None,
                    provider_meta={"index": i},
                )
            )
            emit(on_progress, Progress(stage="downloading", done=i + 1, total=count))
        return AdapterOutput(blobs=blobs)

    async def ping(self) -> Availability:
        now = datetime.now(UTC)
        try:
            headers = self._auth()
            t0 = time.monotonic()
            resp = await aguarded(self.name, lambda: self.client.get("/v1/user", headers=headers))
            raise_for_status(resp, self.name)
            return Availability(ok=True, latency_ms=int((time.monotonic() - t0) * 1000), detail="ok", checked_at=now)
        except ProviderUnavailable as exc:
            return Availability(ok=False, detail=exc.reason, checked_at=now)
        except ProviderFailure:
            return Availability(ok=False, detail="unreachable", checked_at=now)

    def list_models(self) -> list[MediaModelSpec]:
        return []

    async def aclose(self) -> None:
        await self.client.aclose()
