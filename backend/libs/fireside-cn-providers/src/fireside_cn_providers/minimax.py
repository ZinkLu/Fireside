"""MiniMax：TTS（``/v1/t2a_v2``，hex 内联产物）与文生图（``/v1/image_generation``，base64 产物）。

业务失败不看 HTTP 状态码（通常仍是 200），看 ``base_resp.status_code``：
- 1001 超时 / 1002 限流 → ``ProviderTransient``
- 1004 鉴权失败 → ``ProviderRejected(reason="auth")``
- 1026 涉敏 → ``ProviderRejected(reason="content_policy")``
- 1042 非法字符 → ``ProviderRejected(reason="request")``
- 其余非 0 → ``ProviderRejected(reason="request")``
图像额外的 ``metadata.failed_count > 0`` 是安全审核拦截：全部失败 → content_policy；部分失败按 ``filtered`` 上报。
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from math import gcd
from typing import Any

import httpx
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_llm.http import raise_for_status
from fireside_llm.models.spec import Availability
from fireside_mediagen.models.spec import MediaModelSpec, OptionSpec, PriceRule
from fireside_mediagen.options import parse_size
from fireside_mediagen.providers import AdapterOutput, KeyFn, ProgressFn, aguarded, emit, make_async_client, sniff_mime
from fireside_mediagen.purposes import Modality, Unit
from fireside_mediagen.types import GeneratedBlob, GenerationRequest, Progress

logger = logging.getLogger(__name__)

TTS_PATH = "/v1/t2a_v2"
IMAGE_PATH = "/v1/image_generation"
DEFAULT_BASE_URL = "https://api.minimaxi.com"

# 官方按量付费价（2026-10-14 核实）按 1 USD = 7.2 CNY 折算：
# speech-2.8-hd / speech-02-hd ¥3.5/万字符 → 3.5/1e4/7.2*1e6 ≈ 49 usd_micros/字符
_TTS_HD_USD_MICROS_PER_CHARACTER = 49
# image-01 ¥0.025/张 → 0.025/7.2*1e6 ≈ 3472 usd_micros/张
_IMAGE_USD_MICROS_PER_IMAGE = 3472

_TRANSIENT_CODES = {1001, 1002}
_AUTH_CODES = {1004}
_CONTENT_POLICY_CODES = {1026}

_AUDIO_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "flac": "audio/flac", "pcm": "audio/wav"}


def _raise_biz_error(name: str, status_code: int, status_msg: str) -> None:
    if status_code in _TRANSIENT_CODES:
        raise ProviderTransient(name, f"base_resp {status_code}: {status_msg}", status=200)
    if status_code in _AUTH_CODES:
        raise ProviderRejected(name, f"base_resp {status_code}: {status_msg}", status=200, reason="auth")
    if status_code in _CONTENT_POLICY_CODES:
        raise ProviderRejected(name, f"base_resp {status_code}: {status_msg}", status=200, reason="content_policy")
    raise ProviderRejected(name, f"base_resp {status_code}: {status_msg}", status=200, reason="request")


def _check_base_resp(name: str, payload: Mapping[str, Any]) -> None:
    base_resp = payload.get("base_resp") or {}
    status_code = base_resp.get("status_code")
    if isinstance(status_code, int) and status_code != 0:
        _raise_biz_error(name, status_code, str(base_resp.get("status_msg") or ""))


def _aspect_ratio(size: object) -> str:
    """抽象层 ``1024x1024`` 风格 → API 的 ``16:9`` 形式；枚举值已选好，约分后落在 API 支持集合内。"""
    w, h = parse_size(size, (1024, 1024))
    g = gcd(w, h)
    reduced = f"{w // g}:{h // g}"
    return {"7:3": "21:9"}.get(reduced, reduced)  # API 只认 21:9 写法


class MiniMaxAdapter:
    name = "minimax"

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
        voice_setting: dict[str, Any] = {
            "voice_id": options.get("voice") or "male-qn-qingse",
            "speed": float(options.get("speed") or 1.0),
            "vol": 1.0,
            "pitch": 0,
        }
        if options.get("emotion"):
            voice_setting["emotion"] = options["emotion"]
        fmt = str(options.get("response_format") or "mp3")
        body: dict[str, Any] = {
            "model": spec.api_model,
            "text": req.prompt.text,
            "voice_setting": voice_setting,
            "audio_setting": {"format": fmt, "sample_rate": 32000, "bitrate": 128000, "channel": 1},
            "output_format": "hex",
        }
        emit(on_progress, Progress(stage="submitted", done=0, total=1))
        resp = await aguarded(
            self.name, lambda: self.client.post(TTS_PATH, json=body, headers=headers, timeout=timeout_s)
        )
        raise_for_status(resp, self.name)
        payload = resp.json()
        _check_base_resp(self.name, payload)
        data = payload.get("data") or {}
        hex_audio = data.get("audio")
        if not isinstance(hex_audio, str) or not hex_audio:
            raise ProviderRejected(self.name, "response carries no hex audio", status=200, reason="invalid_response")
        extra = payload.get("extra_info") or {}
        raw = bytes.fromhex(hex_audio)
        usage_characters = extra.get("usage_characters") if isinstance(extra.get("usage_characters"), int) else None
        duration_ms = extra.get("audio_length") if isinstance(extra.get("audio_length"), int) else None
        blob = GeneratedBlob(
            data=raw,
            mime=sniff_mime(raw) or _AUDIO_MIME.get(fmt, "audio/mpeg"),
            duration_ms=duration_ms,
            provider_meta={"voice": voice_setting["voice_id"], "usage_characters": usage_characters},
        )
        emit(on_progress, Progress(stage="downloading", done=1, total=1))
        cost = None
        unit_price = spec.price.usd_micros_per_unit
        if usage_characters is not None and unit_price is not None:
            cost = usage_characters * unit_price
        return AdapterOutput(blobs=[blob], cost_usd_micros=cost)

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
        body: dict[str, Any] = {
            "model": spec.api_model,
            "prompt": req.prompt.text,
            "aspect_ratio": _aspect_ratio(options.get("size")),
            "n": count,
            "response_format": "base64",
            "prompt_optimizer": False,
            "aigc_watermark": False,
        }
        if req.prompt.seed is not None:
            body["seed"] = req.prompt.seed
        emit(on_progress, Progress(stage="submitted", done=0, total=count))
        resp = await aguarded(
            self.name, lambda: self.client.post(IMAGE_PATH, json=body, headers=headers, timeout=timeout_s)
        )
        raise_for_status(resp, self.name)
        payload = resp.json()
        _check_base_resp(self.name, payload)
        metadata = payload.get("metadata") or {}
        failed = metadata.get("failed_count") if isinstance(metadata.get("failed_count"), int) else 0
        encoded = (payload.get("data") or {}).get("image_base64") or []
        w, h = parse_size(options.get("size"), (1024, 1024))
        blobs: list[GeneratedBlob] = []
        for i, item in enumerate(encoded):
            raw = base64.b64decode(item)
            blobs.append(
                GeneratedBlob(
                    data=raw,
                    mime=sniff_mime(raw) or "image/jpeg",
                    width=w,
                    height=h,
                    seed=req.prompt.seed,
                    provider_meta={"index": i},
                )
            )
        if not blobs:
            reason = "content_policy" if failed else "invalid_response"
            raise ProviderRejected(
                self.name,
                f"no images returned (failed_count={failed})",
                status=resp.status_code,
                reason=reason,
            )
        emit(on_progress, Progress(stage="downloading", done=len(blobs), total=count))
        return AdapterOutput(blobs=blobs, filtered=max(failed, count - len(blobs)))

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
    # 系统音色举例，完整列表以 MiniMax 控制台为准
    "voice": OptionSpec(
        kind="enum",
        values=(
            "male-qn-qingse",
            "male-qn-jingying",
            "male-qn-badao",
            "female-shaonv",
            "female-yujie",
            "female-tianmei",
            "presenter_male",
            "presenter_female",
        ),
        default="male-qn-qingse",
    ),
    "speed": OptionSpec(kind="float", min=0.5, max=2.0, default=1.0),
    "response_format": OptionSpec(kind="enum", values=("mp3", "wav", "flac"), default="mp3"),
    "emotion": OptionSpec(
        kind="enum",
        values=("happy", "sad", "angry", "fearful", "disgusted", "surprised", "calm", "fluent", "whisper"),
    ),
}

# size 用抽象层的 WxH 风格（512-2048、8 的倍数），约分后恰为 API 支持的 aspect_ratio。
_IMAGE_OPTIONS: dict[str, OptionSpec] = {
    "size": OptionSpec(
        kind="enum",
        values=(
            "1024x1024",  # 1:1
            "1024x576",  # 16:9
            "576x1024",  # 9:16
            "1024x768",  # 4:3
            "768x1024",  # 3:4
            "1152x768",  # 3:2
            "768x1152",  # 2:3
            "1344x576",  # 21:9
        ),
        default="1024x1024",
    ),
}

_MINIMAX_PRICING_META = {
    "pricing_checked_at": "2026-10-14",
    "source": "https://platform.minimax.cn/docs/guides/pricing-paygo",
}

MODELS: tuple[MediaModelSpec, ...] = (
    MediaModelSpec(
        id="minimax:speech-2.8-hd",
        provider="minimax",
        modality=Modality.audio,
        capabilities=frozenset({"text_to_speech"}),
        options=_TTS_OPTIONS,
        price=PriceRule(unit=Unit.character, usd_micros_per_unit=_TTS_HD_USD_MICROS_PER_CHARACTER),
        max_count=1,
        meta={**_MINIMAX_PRICING_META, "cny_per_10k_characters": "3.5"},
    ),
    MediaModelSpec(
        id="minimax:speech-02-hd",
        provider="minimax",
        modality=Modality.audio,
        capabilities=frozenset({"text_to_speech"}),
        options=_TTS_OPTIONS,
        price=PriceRule(unit=Unit.character, usd_micros_per_unit=_TTS_HD_USD_MICROS_PER_CHARACTER),
        max_count=1,
        meta={**_MINIMAX_PRICING_META, "cny_per_10k_characters": "3.5"},
    ),
    MediaModelSpec(
        id="minimax:image-01",
        provider="minimax",
        modality=Modality.image,
        capabilities=frozenset({"text_to_image", "seed"}),
        options=_IMAGE_OPTIONS,
        price=PriceRule(unit=Unit.image, usd_micros_per_unit=_IMAGE_USD_MICROS_PER_IMAGE),
        max_count=9,
        meta={**_MINIMAX_PRICING_META, "cny_per_image": "0.025"},
    ),
)
