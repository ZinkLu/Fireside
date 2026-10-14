"""火山方舟 Ark：Seedream 文生图（OpenAI 兼容的 ``/api/v3/images/generations``）。

与豆包语音（doubao）是两套 Key、两个控制台，所以是独立 provider（env key ``ARK_API_KEY``）。
- 产物默认 ``response_format="b64_json"`` 内联；响应里若给 ``url`` 形式也二次下载。
- Seedream 不直接支持负面词：不声明 ``negative_prompt`` 能力，网关会裁掉 ``Prompt.negative``。
- 错误分类走标准 ``raise_for_status``（429/5xx transient，401/403 auth，其余 request）。
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llm.http import raise_for_status
from fireside_llm.models.spec import Availability
from fireside_mediagen.models.spec import MediaModelSpec, OptionSpec, PriceRule
from fireside_mediagen.options import parse_size
from fireside_mediagen.providers import AdapterOutput, KeyFn, ProgressFn, aguarded, emit, make_async_client, sniff_mime
from fireside_mediagen.purposes import Modality, Unit
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

IMAGES_PATH = "/api/v3/images/generations"
DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com"


class ArkAdapter:
    name = "ark"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.key_fn = key_fn
        self.client = make_async_client(
            endpoint.base_url or DEFAULT_BASE_URL, timeout_s=endpoint.timeout_s, transport=transport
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
        size = str(options.get("size") or "2048x2048")
        payload: dict[str, Any] = {
            "model": spec.api_model,
            "prompt": req.prompt.text,
            "size": size,
            "response_format": "b64_json",
            "watermark": False,
            "n": count,
        }
        if req.prompt.seed is not None:
            payload["seed"] = req.prompt.seed
        emit(on_progress, Progress(stage="submitted", done=0, total=count))
        resp = await aguarded(
            self.name, lambda: self.client.post(IMAGES_PATH, json=payload, headers=headers, timeout=timeout_s)
        )
        raise_for_status(resp, self.name)
        items = resp.json().get("data") or []
        w, h = parse_size(size, (2048, 2048)) if "x" in size else (None, None)  # "2K"/"4K" 不写死宽高
        blobs: list[GeneratedBlob] = []
        for i, item in enumerate(items):
            emit(on_progress, Progress(stage="downloading", done=i, total=count))
            if item.get("b64_json"):
                raw = base64.b64decode(item["b64_json"])
                delivery = "base64"
            elif item.get("url"):
                dl = await aguarded(self.name, lambda u=item["url"]: self.client.get(u, timeout=timeout_s))
                raise_for_status(dl, self.name)
                raw = dl.content
                delivery = "url"
            else:
                continue
            blobs.append(
                GeneratedBlob(
                    data=raw,
                    mime=sniff_mime(raw) or "image/png",
                    width=w,
                    height=h,
                    seed=req.prompt.seed,
                    provider_meta={"index": i, "delivery": delivery},
                )
            )
        if not blobs:
            raise ProviderRejected(
                self.name, "no images returned (content_policy?)", status=resp.status_code, reason="content_policy"
            )
        emit(on_progress, Progress(stage="downloading", done=len(blobs), total=count))
        return AdapterOutput(blobs=blobs, filtered=max(0, count - len(blobs)))

    async def ping(self) -> Availability:
        """无轻量探活端点：有 key 即视为可用（unverified），无 key 报 missing_key。"""
        now = datetime.now(UTC)
        try:
            self._auth()
        except ProviderUnavailable as exc:
            return Availability(ok=False, detail=exc.reason, checked_at=now)
        except ProviderFailure:
            return Availability(ok=False, detail="unreachable", checked_at=now)
        return Availability(ok=True, detail="unverified", checked_at=now)

    def list_models(self) -> list[MediaModelSpec]:
        return list(MODELS)

    async def aclose(self) -> None:
        await self.client.aclose()


_IMAGE_OPTIONS: dict[str, OptionSpec] = {
    "size": OptionSpec(
        kind="enum",
        values=("2048x2048", "2304x1728", "1728x2304", "2560x1440", "1440x2560", "2K", "4K"),
        default="2048x2048",
    ),
}

# 官方模型价格页（2026-10-14 核实）按 1 USD = 7.2 CNY 折算：
# doubao-seedream-4-0 输出图 0.20 元/张（输入图免费）→ 0.20/7.2*1e6 ≈ 27778 usd_micros/张
_SEEDREAM40_USD_MICROS_PER_IMAGE = 27778
# doubao-seedream-4-5 输出图 0.25 元/张 → 0.25/7.2*1e6 ≈ 34722 usd_micros/张
_SEEDREAM45_USD_MICROS_PER_IMAGE = 34722

_ARK_PRICING_META = {
    "pricing_checked_at": "2026-10-14",
    "source": "https://www.volcengine.com/docs/82379/1099320",
}

MODELS: tuple[MediaModelSpec, ...] = (
    MediaModelSpec(
        id="ark:doubao-seedream-4-0-250828",
        provider="ark",
        modality=Modality.image,
        capabilities=frozenset({"text_to_image", "seed"}),
        options=_IMAGE_OPTIONS,
        price=PriceRule(unit=Unit.image, usd_micros_per_unit=_SEEDREAM40_USD_MICROS_PER_IMAGE),
        max_count=4,
        meta={**_ARK_PRICING_META, "cny_per_image": "0.20（输出图，输入图免费）"},
    ),
    MediaModelSpec(
        id="ark:doubao-seedream-4-5-251128",
        provider="ark",
        modality=Modality.image,
        capabilities=frozenset({"text_to_image", "seed"}),
        options=_IMAGE_OPTIONS,
        price=PriceRule(unit=Unit.image, usd_micros_per_unit=_SEEDREAM45_USD_MICROS_PER_IMAGE),
        max_count=4,
        meta={**_ARK_PRICING_META, "cny_per_image": "0.25（输出图，输入图免费）"},
    ),
)
