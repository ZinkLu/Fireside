"""ComfyUI 本地端点：工作流 JSON 模板
（``{{prompt}}`` ``{{negative}}`` ``{{seed}}`` ``{{width}}`` ``{{height}}`` ``{{duration_s}}`` 占位）；
``list_models`` 列出模板（local、价格 0）；``/prompt`` 提交 + ``/history`` 轮询 + ``/view`` 取回。

模板文件可以是 ComfyUI API 格式的工作流本身（可带 ``"_fireside": {...}`` 元数据键），也可以是
``{"_fireside": {"modality": "image"|"audio", "capabilities": [...], "options": {...}}, "workflow": {...}}``。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fireside_llm.errors import ProviderFailure, ProviderRejected
from fireside_llm.http import raise_for_status
from fireside_llm.models.spec import Availability
from fireside_llm.retry import Sleep, default_sleep

from fireside_mediagen._providers.base import AdapterOutput, ProgressFn, emit, probe_image_dims, sniff_mime
from fireside_mediagen._providers.http import aguarded, make_async_client
from fireside_mediagen.config import ComfyUIEndpoint
from fireside_mediagen.models.catalog import option_from_dict
from fireside_mediagen.models.spec import MediaModelSpec, OptionSpec, PriceRule
from fireside_mediagen.options import parse_size
from fireside_mediagen.polling import poll_until
from fireside_mediagen.purposes import Modality, Unit
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

REQUIRED_PLACEHOLDER = "{{prompt}}"


def comfy_provider_name(endpoint: str) -> str:
    return f"comfyui:{endpoint}"


def comfy_model_id(endpoint: str, template: str) -> str:
    return f"comfyui:{template}" if endpoint == "local" else f"comfyui:{endpoint}/{template}"


def substitute(node: object, values: Mapping[str, object]) -> object:
    """把模板中的 ``{{key}}`` 替换为值；整串占位保留数值类型。"""
    if isinstance(node, dict):
        return {k: substitute(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [substitute(v, values) for v in node]
    if isinstance(node, str):
        stripped = node.strip()
        if stripped.startswith("{{") and stripped.endswith("}}") and stripped.count("{{") == 1:
            key = stripped[2:-2].strip()
            if key in values:
                return values[key]
        out = node
        for key, value in values.items():
            out = out.replace("{{" + key + "}}", "" if value is None else str(value))
        return out
    return node


class ComfyUIAdapter:
    def __init__(
        self,
        endpoint: ComfyUIEndpoint,
        workflows_dir: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = default_sleep,
        poll_interval_s: float = 2.0,
    ) -> None:
        self.endpoint = endpoint
        self.name = comfy_provider_name(endpoint.name)
        self.workflows_dir = workflows_dir
        self.sleep = sleep
        self.poll_interval_s = poll_interval_s
        self.client = make_async_client(endpoint.base_url, timeout_s=endpoint.timeout_s, transport=transport)

    # ------------------------------------------------------------ 模板
    def _load(self, path: Path) -> tuple[dict[str, Any], dict[str, Any]] | None:
        try:
            text = path.read_text(encoding="utf-8")
            raw = json.loads(text)
        except (OSError, ValueError):
            logger.warning("comfyui template %s could not be read; skipped", path)
            return None
        if REQUIRED_PLACEHOLDER not in text:
            logger.warning("comfyui template %s has no %s placeholder; skipped", path.name, REQUIRED_PLACEHOLDER)
            return None
        if not isinstance(raw, dict):
            return None
        meta = dict(raw.get("_fireside") or {})
        workflow = (
            raw.get("workflow")
            if isinstance(raw.get("workflow"), dict)
            else {k: v for k, v in raw.items() if k != "_fireside"}
        )
        return meta, workflow

    def list_models(self) -> list[MediaModelSpec]:
        if not self.workflows_dir.is_dir():
            logger.info("comfyui workflows dir %s does not exist", self.workflows_dir)
            return []
        specs: list[MediaModelSpec] = []
        for path in sorted(self.workflows_dir.glob("*.json")):
            loaded = self._load(path)
            if loaded is None:
                continue
            meta, _ = loaded
            modality = Modality(meta.get("modality", "image"))
            if modality == Modality.image:
                caps = meta.get("capabilities") or ["text_to_image", "negative_prompt", "seed"]
                options: dict[str, OptionSpec] = {"size": OptionSpec(kind="str", default="1024x1024")}
                unit = Unit.image
            else:
                caps = meta.get("capabilities") or ["text_to_music", "text_to_sfx", "duration", "seed"]
                options = {"duration_s": OptionSpec(kind="float", min=1, max=600, default=10)}
                unit = Unit.second
            for k, v in (meta.get("options") or {}).items():
                options[k] = option_from_dict(v)
            specs.append(
                MediaModelSpec(
                    id=comfy_model_id(self.endpoint.name, path.stem),
                    provider=self.name,
                    modality=modality,
                    capabilities=frozenset(caps),
                    options=options,
                    price=PriceRule(unit=unit, usd_micros_per_unit=0),
                    local=True,
                    max_count=int(meta.get("max_count", 4)),
                    model_name=path.stem,
                    meta={"template": str(path)},
                )
            )
        logger.info("comfyui endpoint %s offers %d workflow(s)", self.endpoint.name, len(specs))
        return specs

    # ------------------------------------------------------------ 生成
    async def generate(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        count: int,
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput:
        template = Path(spec.meta.get("template") or self.workflows_dir / f"{spec.api_model}.json")
        loaded = await asyncio.to_thread(self._load, template)  # 本地文件读取，不占事件循环
        if loaded is None:
            raise ProviderRejected(self.name, f"workflow template {spec.api_model} unusable", status=None)
        _, workflow = loaded
        w, h = parse_size(options.get("size"), (1024, 1024))
        blobs: list[GeneratedBlob] = []
        base_seed = req.prompt.seed if req.prompt.seed is not None else uuid.uuid4().int % 2**31
        for i in range(count):
            values = {
                "prompt": req.prompt.text,
                "negative": req.prompt.negative or "",
                "seed": base_seed + i,
                "width": w,
                "height": h,
                "duration_s": options.get("duration_s", 10),
            }
            body = {"prompt": substitute(workflow, values), "client_id": "fireside"}
            resp = await aguarded(self.name, lambda b=body: self.client.post("/prompt", json=b, timeout=timeout_s))
            raise_for_status(resp, self.name)
            prompt_id = resp.json().get("prompt_id")
            emit(on_progress, Progress(stage="submitted", done=i, total=count))
            logger.info("comfyui prompt %s queued on %s", prompt_id, self.endpoint.name)

            async def check(pid: str = prompt_id) -> dict[str, Any] | None:
                r = await aguarded(self.name, lambda: self.client.get(f"/history/{pid}"))
                raise_for_status(r, self.name)
                data = r.json().get(pid)
                if not data:
                    return None
                status = (data.get("status") or {}).get("status_str")
                if status == "error":
                    raise ProviderRejected(self.name, "workflow execution failed", reason="request")
                return data if data.get("outputs") else None

            hist = await poll_until(
                check,
                provider=self.name,
                interval_s=self.poll_interval_s,
                timeout_s=timeout_s,
                sleep=self.sleep,
                on_tick=lambda t, i=i: emit(on_progress, Progress(stage="rendering", done=i, total=count)),
            )
            emit(on_progress, Progress(stage="downloading", done=i, total=count))
            for node_out in hist.get("outputs", {}).values():
                for key in ("images", "audio", "gifs"):
                    for f in node_out.get(key, []) or []:
                        params = {
                            "filename": f.get("filename"),
                            "subfolder": f.get("subfolder", ""),
                            "type": f.get("type", "output"),
                        }
                        dl = await aguarded(
                            self.name, lambda p=params: self.client.get("/view", params=p, timeout=timeout_s)
                        )
                        raise_for_status(dl, self.name)
                        data = dl.content
                        mime = sniff_mime(data) or dl.headers.get("content-type", "application/octet-stream")
                        if spec.modality == Modality.image:
                            iw, ih = await probe_image_dims(data)
                            blobs.append(
                                GeneratedBlob(
                                    data=data,
                                    mime=mime,
                                    width=iw,
                                    height=ih,
                                    seed=base_seed + i,
                                    provider_meta={"prompt_id": prompt_id},
                                )
                            )
                        else:
                            dur = options.get("duration_s")
                            blobs.append(
                                GeneratedBlob(
                                    data=data,
                                    mime=mime,
                                    seed=base_seed + i,
                                    duration_ms=int(float(dur) * 1000) if dur else None,
                                    provider_meta={"prompt_id": prompt_id},
                                )
                            )
        return AdapterOutput(blobs=blobs)

    async def ping(self) -> Availability:
        now = datetime.now(UTC)
        t0 = time.monotonic()
        try:
            resp = await aguarded(self.name, lambda: self.client.get("/system_stats"))
            raise_for_status(resp, self.name)
        except ProviderFailure:
            return Availability(ok=False, detail="unreachable", checked_at=now)
        return Availability(ok=True, latency_ms=int((time.monotonic() - t0) * 1000), detail="ok", checked_at=now)

    async def aclose(self) -> None:
        await self.client.aclose()
