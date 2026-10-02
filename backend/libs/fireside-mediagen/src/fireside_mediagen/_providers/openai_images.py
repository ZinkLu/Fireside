"""OpenAI Images API（``/images/generations`` 与 ``/images/edits``）。密钥复用 llm 的 ``openai`` 条目。"""

from __future__ import annotations

import base64
import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llm.http import raise_for_status
from fireside_llm.models.spec import Availability

from fireside_mediagen._providers.base import AdapterOutput, KeyFn, ProgressFn, emit
from fireside_mediagen._providers.http import aguarded, make_async_client
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.options import parse_size
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)


class OpenAIImagesAdapter:
    name = "openai"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.key_fn = key_fn
        self.client = make_async_client(
            endpoint.base_url or "https://api.openai.com/v1", timeout_s=endpoint.timeout_s, transport=transport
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
        emit(on_progress, Progress(stage="submitted", done=0, total=count))
        payload: dict[str, Any] = {"model": spec.api_model, "prompt": req.prompt.text, "n": count}
        for k in ("size", "quality", "background"):
            if k in options:
                payload[k] = options[k]
        if req.references:
            ref = req.references[0]
            files = {"image": ("reference", ref.data, ref.mime)}
            data = {k: str(v) for k, v in payload.items()}
            resp = await aguarded(
                self.name,
                lambda: self.client.post("images/edits", data=data, files=files, headers=headers, timeout=timeout_s),
            )
        else:
            resp = await aguarded(
                self.name,
                lambda: self.client.post("images/generations", json=payload, headers=headers, timeout=timeout_s),
            )
        raise_for_status(resp, self.name)
        emit(on_progress, Progress(stage="downloading", done=0, total=count))
        items = resp.json().get("data") or []
        w, h = parse_size(options.get("size"), (1024, 1024))
        blobs: list[GeneratedBlob] = []
        for i, item in enumerate(items):
            if item.get("b64_json"):
                raw = base64.b64decode(item["b64_json"])
            elif item.get("url"):
                url = item["url"]
                dl = await aguarded(self.name, lambda u=url: self.client.get(u, timeout=timeout_s))
                raise_for_status(dl, self.name)
                raw = dl.content
            else:
                continue
            blobs.append(GeneratedBlob(data=raw, mime="image/png", width=w, height=h, provider_meta={"index": i}))
        if not blobs:
            raise ProviderRejected(
                self.name, "no images returned (content_policy?)", status=resp.status_code, reason="content_policy"
            )
        return AdapterOutput(blobs=blobs, filtered=max(0, count - len(blobs)))

    async def ping(self) -> Availability:
        now = datetime.now(UTC)
        try:
            headers = self._auth()
            t0 = time.monotonic()
            resp = await aguarded(self.name, lambda: self.client.get("models", headers=headers))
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
