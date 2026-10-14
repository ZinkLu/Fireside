"""阿里百炼 DashScope：Qwen TTS 与 Qwen-Image 文生图（共用 multimodal-generation 端点）。

- TTS（``qwen3-tts-flash`` 等）：``input.text`` / ``input.voice``，产物优先取 ``output.audio.data``
  （base64），否则二次下载 ``output.audio.url``（OSS 签名 URL，无需鉴权头，24h 有效）。单次文本 ≤600 字符。
- 图像（``qwen-image-2.0-pro`` 等）：``input.messages`` + ``parameters``；``size`` 用星号格式
  （抽象层枚举是 ``2048x2048`` 风格，这里把 ``x`` 换成 ``*``）。产物是 24h 有效的签名 URL，逐个下载。
- 失败：HTTP 非 2xx 走 ``raise_for_status``；HTTP 200 但顶层 ``code`` 非空按错误码分类（见 ``_raise_api_error``）。
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_llm.http import raise_for_status
from fireside_llm.models.spec import Availability
from fireside_mediagen.models.spec import MediaModelSpec, OptionSpec, PriceRule
from fireside_mediagen.providers import AdapterOutput, KeyFn, ProgressFn, aguarded, emit, make_async_client, sniff_mime
from fireside_mediagen.purposes import Modality, Unit
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

GENERATION_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com"

# 官方原价（华北2·北京，2026-10-14 核实）按 1 USD = 7.2 CNY 折算：
# qwen3-tts-flash 0.8 元/万字符 → 0.8/1e4/7.2*1e6 ≈ 11 usd_micros/字符
_TTS_USD_MICROS_PER_CHARACTER = 11
# qwen-image-2.0-pro 0.5 元/张 → 0.5/7.2*1e6 ≈ 69444 usd_micros/张
_IMAGE_PRO_USD_MICROS_PER_IMAGE = 69444

# HTTP 200 但业务失败的 code 分类（官方错误码文档）；其余一律按 request 拒绝
_TRANSIENT_CODES = {"throttling", "ratelimited", "serviceunavailable", "internalerror", "requesttimeout"}
_AUTH_CODES = {"invalidapikey", "accessdenied", "unauthorized"}
_CONTENT_POLICY_CODES = {"datainspectionfailed", "ipinfringement"}


def _raise_api_error(name: str, code: str, message: str) -> None:
    lowered = code.lower()
    if lowered in _TRANSIENT_CODES or "throttl" in lowered:
        raise ProviderTransient(name, f"{code}: {message}", status=200)
    if lowered in _AUTH_CODES or "apikey" in lowered.replace("_", ""):
        raise ProviderRejected(name, f"{code}: {message}", status=200, reason="auth")
    if lowered in _CONTENT_POLICY_CODES or "inspection" in lowered:
        raise ProviderRejected(name, f"{code}: {message}", status=200, reason="content_policy")
    raise ProviderRejected(name, f"{code}: {message}", status=200, reason="request")


def _check_biz_error(name: str, payload: Mapping[str, Any]) -> None:
    code = str(payload.get("code") or "")
    if code:
        _raise_api_error(name, code, str(payload.get("message") or ""))


def _reported_cost(spec: MediaModelSpec, characters: int | None) -> int | None:
    """usage.characters 是实报字符数；目录单价已知时换算成实际费用，否则交回目录估算。"""
    unit_price = spec.price.usd_micros_per_unit
    if characters is None or unit_price is None:
        return None
    return characters * unit_price


class DashScopeAdapter:
    name = "dashscope"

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
        if spec.modality == Modality.audio:
            return await self._generate_tts(spec, req, options, on_progress, timeout_s)
        return await self._generate_image(spec, req, options, count, on_progress, timeout_s)

    # ------------------------------------------------------------ TTS
    async def _generate_tts(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput:
        headers = self._auth()
        input_: dict[str, Any] = {"text": req.prompt.text, "voice": options.get("voice") or "Cherry"}
        language = options.get("language_type")
        if language:  # 不传则服务端按 Auto 处理
            input_["language_type"] = language
        emit(on_progress, Progress(stage="submitted", done=0, total=1))
        resp = await aguarded(
            self.name,
            lambda: self.client.post(
                GENERATION_PATH,
                json={"model": spec.api_model, "input": input_},
                headers=headers,
                timeout=timeout_s,
            ),
        )
        raise_for_status(resp, self.name)
        payload = resp.json()
        _check_biz_error(self.name, payload)
        audio = (payload.get("output") or {}).get("audio") or {}
        usage = payload.get("usage") or {}
        characters = usage.get("characters") if isinstance(usage.get("characters"), int) else None
        emit(on_progress, Progress(stage="downloading", done=0, total=1))
        meta: dict[str, Any] = {"characters": characters, "voice": input_["voice"]}
        if audio.get("data"):  # base64 内联产物
            raw = base64.b64decode(audio["data"])
            meta["delivery"] = "base64"
        elif audio.get("url"):
            dl = await aguarded(self.name, lambda u=audio["url"]: self.client.get(u, timeout=timeout_s))
            raise_for_status(dl, self.name)
            raw = dl.content
            meta["delivery"] = "url"
        else:
            raise ProviderRejected(self.name, "response carries neither audio.data nor audio.url", status=200)
        blob = GeneratedBlob(
            data=raw,
            mime=sniff_mime(raw) or "audio/wav",
            provider_meta=meta,
        )
        emit(on_progress, Progress(stage="downloading", done=1, total=1))
        return AdapterOutput(blobs=[blob], cost_usd_micros=_reported_cost(spec, characters))

    # ------------------------------------------------------------ 图像
    async def _generate_image(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        count: int,
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput:
        headers = self._auth()
        parameters: dict[str, Any] = {
            "size": str(options.get("size") or "2048x2048").replace("x", "*"),  # API 用星号分隔
            "prompt_extend": True,
            "watermark": False,
            "n": count,
        }
        if req.prompt.negative:
            parameters["negative_prompt"] = req.prompt.negative
        if req.prompt.seed is not None:
            parameters["seed"] = req.prompt.seed
        body: dict[str, Any] = {
            "model": spec.api_model,
            "input": {"messages": [{"role": "user", "content": [{"text": req.prompt.text}]}]},
            "parameters": parameters,
        }
        emit(on_progress, Progress(stage="submitted", done=0, total=count))
        resp = await aguarded(
            self.name,
            lambda: self.client.post(GENERATION_PATH, json=body, headers=headers, timeout=timeout_s),
        )
        raise_for_status(resp, self.name)
        payload = resp.json()
        _check_biz_error(self.name, payload)
        choices = (payload.get("output") or {}).get("choices") or []
        usage = payload.get("usage") or {}
        blobs: list[GeneratedBlob] = []
        index = 0
        for choice in choices:
            for item in (choice.get("message") or {}).get("content") or []:
                url = item.get("image")
                if not url:
                    continue
                emit(on_progress, Progress(stage="downloading", done=index, total=count))
                dl = await aguarded(self.name, lambda u=url: self.client.get(u, timeout=timeout_s))
                raise_for_status(dl, self.name)
                raw = dl.content
                blobs.append(
                    GeneratedBlob(
                        data=raw,
                        mime=sniff_mime(raw) or "image/png",
                        width=usage.get("width") if isinstance(usage.get("width"), int) else None,
                        height=usage.get("height") if isinstance(usage.get("height"), int) else None,
                        seed=req.prompt.seed,
                        provider_meta={"index": index, "delivery": "url"},
                    )
                )
                index += 1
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


_TTS_OPTIONS: dict[str, OptionSpec] = {
    # 系统音色举例，完整列表以百炼控制台为准
    "voice": OptionSpec(
        kind="enum",
        values=("Cherry", "Ethan", "Chelsie", "Serena", "Dylan", "Jada", "Sunny"),
        default="Cherry",
    ),
    "language_type": OptionSpec(
        kind="enum",
        values=("Auto", "Chinese", "English", "German", "Italian", "Portuguese", "Spanish", "Japanese", "Korean"),
        default="Auto",
    ),
}

_IMAGE_OPTIONS: dict[str, OptionSpec] = {
    "size": OptionSpec(
        kind="enum",
        values=("2048x2048", "2688x1536", "1536x2688", "2368x1728", "1728x2368"),
        default="2048x2048",
    ),
}

MODELS: tuple[MediaModelSpec, ...] = (
    MediaModelSpec(
        id="dashscope:qwen3-tts-flash",
        provider="dashscope",
        modality=Modality.audio,
        capabilities=frozenset({"text_to_speech"}),
        options=_TTS_OPTIONS,
        price=PriceRule(unit=Unit.character, usd_micros_per_unit=_TTS_USD_MICROS_PER_CHARACTER),
        max_count=1,
        meta={
            "pricing_checked_at": "2026-10-14",
            "source": "https://help.aliyun.com/zh/model-studio/qwen3-tts-flash",
            "cny_per_10k_characters": "0.8（华北2·北京原价，不含限时优惠）",
        },
    ),
    MediaModelSpec(
        id="dashscope:qwen-image-2.0-pro",
        provider="dashscope",
        modality=Modality.image,
        capabilities=frozenset({"text_to_image", "negative_prompt", "seed"}),
        options=_IMAGE_OPTIONS,
        price=PriceRule(unit=Unit.image, usd_micros_per_unit=_IMAGE_PRO_USD_MICROS_PER_IMAGE),
        max_count=4,
        meta={
            "pricing_checked_at": "2026-10-14",
            "source": "https://help.aliyun.com/zh/model-studio/qwen-image-2-0-pro",
            "cny_per_image": "0.5（华北2·北京原价，不含限时优惠）",
        },
    ),
    MediaModelSpec(
        id="dashscope:qwen-image-2.0",
        provider="dashscope",
        modality=Modality.image,
        capabilities=frozenset({"text_to_image", "negative_prompt", "seed"}),
        options=_IMAGE_OPTIONS,
        price=PriceRule(unit=Unit.image, usd_micros_per_unit=None),  # 官方页未单列该条目价格 → cost_unknown
        max_count=4,
        meta={"pricing_checked_at": None, "note": "官方定价页未单列 qwen-image-2.0（非 pro）价格"},
    ),
)
