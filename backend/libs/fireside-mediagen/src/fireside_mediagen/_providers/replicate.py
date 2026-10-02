"""Replicate：任意 ``owner/model`` 作为模型 id；创建预测 + 轮询；取消时调用 cancel。"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llm.http import CONTENT_POLICY_MARKERS, raise_for_status
from fireside_llm.models.spec import Availability
from fireside_llm.retry import Sleep, default_sleep

from fireside_mediagen._providers.base import AdapterOutput, KeyFn, ProgressFn, emit, probe_image_dims, sniff_mime
from fireside_mediagen._providers.http import aguarded, make_async_client
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.polling import poll_until
from fireside_mediagen.purposes import Modality
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)


class ReplicateAdapter:
    name = "replicate"

    def __init__(
        self,
        endpoint: ProviderEndpoint,
        key_fn: KeyFn,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = default_sleep,
        poll_interval_s: float = 2.0,
    ) -> None:
        self.key_fn = key_fn
        self.sleep = sleep
        self.poll_interval_s = poll_interval_s
        self.client = make_async_client(
            endpoint.base_url or "https://api.replicate.com/v1", timeout_s=endpoint.timeout_s, transport=transport
        )

    def _auth(self) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            raise ProviderUnavailable(self.name, "missing api token", reason="missing_key")
        return {"authorization": f"Bearer {key}"}

    def _input(
        self, spec: MediaModelSpec, req: GenerationRequest, options: Mapping[str, Any], count: int
    ) -> dict[str, Any]:
        inp: dict[str, Any] = {"prompt": req.prompt.text}
        if req.prompt.seed is not None:
            inp["seed"] = req.prompt.seed
        if req.prompt.negative:
            inp["negative_prompt"] = req.prompt.negative
        if spec.modality == Modality.image:
            inp["num_outputs"] = count
            if "aspect_ratio" in options:
                inp["aspect_ratio"] = options["aspect_ratio"]
            inp["output_format"] = "png"
        elif "duration_s" in options:
            inp["duration"] = options["duration_s"]
        return inp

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
        body = {"input": self._input(spec, req, options, count)}
        resp = await aguarded(
            self.name,
            lambda: self.client.post(
                f"models/{spec.api_model}/predictions", json=body, headers=headers, timeout=timeout_s
            ),
        )
        raise_for_status(resp, self.name)
        pred = resp.json()
        emit(on_progress, Progress(stage="submitted", done=0, total=count))
        get_url = (pred.get("urls") or {}).get("get") or f"predictions/{pred.get('id')}"
        cancel_url = (pred.get("urls") or {}).get("cancel")
        logger.info("replicate prediction %s created for %s", pred.get("id"), spec.id)

        async def check() -> dict[str, Any] | None:
            r = await aguarded(self.name, lambda: self.client.get(get_url, headers=headers))
            raise_for_status(r, self.name)
            data = r.json()
            status = data.get("status")
            if status == "succeeded":
                return data
            if status in ("failed", "canceled"):
                err = str(data.get("error") or status)
                reason = "content_policy" if any(m in err.lower() for m in CONTENT_POLICY_MARKERS) else "request"
                raise ProviderRejected(self.name, err, reason=reason)
            return None

        try:
            final = (
                pred
                if pred.get("status") == "succeeded"
                else await poll_until(
                    check,
                    provider=self.name,
                    interval_s=self.poll_interval_s,
                    timeout_s=timeout_s,
                    sleep=self.sleep,
                    on_tick=lambda t: emit(on_progress, Progress(stage="rendering", done=0, total=count)),
                )
            )
        except BaseException:
            if cancel_url:
                try:
                    await self.client.post(cancel_url, headers=headers)
                    logger.info("replicate prediction %s cancelled", pred.get("id"))
                except Exception:  # noqa: BLE001
                    logger.warning("replicate cancel failed for %s", pred.get("id"))
            raise
        output = final.get("output")
        urls = output if isinstance(output, list) else [output] if output else []
        blobs: list[GeneratedBlob] = []
        for i, url in enumerate(urls):
            emit(on_progress, Progress(stage="downloading", done=i, total=len(urls)))
            dl = await aguarded(self.name, lambda u=url: self.client.get(u, timeout=timeout_s))
            raise_for_status(dl, self.name)
            data = dl.content
            mime = sniff_mime(data) or dl.headers.get("content-type", "application/octet-stream")
            w, h = await probe_image_dims(data) if spec.modality == Modality.image else (None, None)
            dur = (
                int(float(options["duration_s"]) * 1000)
                if spec.modality == Modality.audio and options.get("duration_s")
                else None
            )
            blobs.append(
                GeneratedBlob(
                    data=data,
                    mime=mime,
                    width=w,
                    height=h,
                    duration_ms=dur,
                    seed=req.prompt.seed,
                    provider_meta={"prediction_id": final.get("id"), "index": i},
                )
            )
        if not blobs:
            raise ProviderRejected(self.name, "prediction returned no output", reason="content_policy")
        return AdapterOutput(
            blobs=blobs,
            filtered=max(0, count - len(blobs)) if spec.modality == Modality.image else 0,
            meta={"predict_time": (final.get("metrics") or {}).get("predict_time")},
        )

    async def ping(self) -> Availability:
        now = datetime.now(UTC)
        try:
            headers = self._auth()
            t0 = time.monotonic()
            resp = await aguarded(self.name, lambda: self.client.get("account", headers=headers))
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
