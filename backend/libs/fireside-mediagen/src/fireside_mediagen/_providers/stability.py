"""Stability AI Stable Image REST（v2beta）：负面描述、种子、image-to-image。"""

from __future__ import annotations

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

from fireside_mediagen._providers.base import AdapterOutput, KeyFn, ProgressFn, emit, probe_image_dims, sniff_mime
from fireside_mediagen._providers.http import aguarded, make_async_client
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

_ENDPOINTS = {
    "stable-image-core": "/v2beta/stable-image/generate/core",
    "stable-image-ultra": "/v2beta/stable-image/generate/ultra",
}


class StabilityAdapter:
    name = "stability"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.key_fn = key_fn
        self.client = make_async_client(
            endpoint.base_url or "https://api.stability.ai", timeout_s=endpoint.timeout_s, transport=transport
        )

    def _auth(self) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
        return {"authorization": f"Bearer {key}", "accept": "image/*"}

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
        model = spec.api_model
        path = _ENDPOINTS.get(model, "/v2beta/stable-image/generate/sd3")
        blobs: list[GeneratedBlob] = []
        filtered = 0
        for i in range(count):
            emit(on_progress, Progress(stage="submitted", done=i, total=count))
            form: dict[str, str] = {"prompt": req.prompt.text, "output_format": "png"}
            if path.endswith("/sd3"):
                form["model"] = model
            if req.prompt.negative:
                form["negative_prompt"] = req.prompt.negative
            if req.prompt.seed is not None:
                form["seed"] = str(req.prompt.seed + i)
            if "aspect_ratio" in options and not req.references:
                form["aspect_ratio"] = str(options["aspect_ratio"])
            files: dict[str, Any] = {"none": ("", b"")}
            if req.references:
                ref = req.references[0]
                files = {"image": ("init", ref.data, ref.mime)}
                form["mode"] = "image-to-image"
                form["strength"] = str(options.get("strength", 0.6))
            resp = await aguarded(
                self.name,
                lambda f=form, fl=files: self.client.post(path, data=f, files=fl, headers=headers, timeout=timeout_s),
            )
            if resp.status_code == 403 or resp.headers.get("finish-reason") == "CONTENT_FILTERED":
                if count == 1:
                    raise ProviderRejected(
                        self.name, "content_moderation", status=resp.status_code, reason="content_policy"
                    )
                filtered += 1
                continue
            raise_for_status(resp, self.name)
            data = resp.content
            w, h = await probe_image_dims(data)
            blobs.append(
                GeneratedBlob(
                    data=data,
                    mime=sniff_mime(data) or "image/png",
                    width=w,
                    height=h,
                    seed=int(resp.headers["seed"]) if resp.headers.get("seed", "").isdigit() else req.prompt.seed,
                    provider_meta={"index": i},
                )
            )
            emit(on_progress, Progress(stage="downloading", done=i + 1, total=count))
        if not blobs:
            raise ProviderRejected(self.name, "all outputs filtered", reason="content_policy")
        return AdapterOutput(blobs=blobs, filtered=filtered)

    async def ping(self) -> Availability:
        now = datetime.now(UTC)
        try:
            headers = self._auth()
            t0 = time.monotonic()
            hdrs = {**headers, "accept": "application/json"}
            resp = await aguarded(self.name, lambda: self.client.get("/v1/user/account", headers=hdrs))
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
