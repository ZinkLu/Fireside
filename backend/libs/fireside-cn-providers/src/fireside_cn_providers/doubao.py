"""豆包语音（火山引擎语音，``openspeech.bytedance.com``）：单向 TTS。

与火山方舟（ark）是两套 Key、两个控制台，所以是独立 provider。
- 鉴权：``X-Api-Key``（不是 Bearer），另有 ``X-Api-Resource-Id``（模型/资源 id）与 ``X-Api-Request-Id``（uuid4）。
- 响应是 HTTP chunked：每行一个 JSON，``data`` 是 base64 音频片段，末行带 ``usage.text_words``。
  适配层一次性读完整 body 按行解析、拼接后 base64 解码（抽象层本来是非流式一次性返回）。
- ``code != 0`` 的失败分类（见 ``_raise_api_error``）：
  - 3003/3005/3030/3031/3032/3040 → ``ProviderTransient``（并发超限 / 超时 / 后端错误类）
  - 3050 → ``ProviderRejected(reason="auth")``（鉴权 / 权限）
  - 3001/3010/3011 及其余 → ``ProviderRejected(reason="request")``（非法请求 / 文本超长 / 参数错误）
- 抽象层 ``speed``（0.25–4.0）映射成 ``speech_rate``：``round((speed - 1) * 100)``，夹在 [-50, 100]
  （0 = 1x，100 = 2x，-50 = 0.5x）。
"""

from __future__ import annotations

import base64
import json
import logging
import uuid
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

TTS_PATH = "/api/v3/tts/unidirectional"
DEFAULT_BASE_URL = "https://openspeech.bytedance.com"

# 官方后付费价（2026-10-14 核实）按 1 USD = 7.2 CNY 折算：
# 豆包语音合成模型 2.0（seed-tts-2.0）3 元/万字符 → 3/1e4/7.2*1e6 ≈ 42 usd_micros/字符
_USD_MICROS_PER_CHARACTER = 42

_TRANSIENT_CODES = {3003, 3005, 3030, 3031, 3032, 3040}
_AUTH_CODES = {3050}

_AUDIO_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg_opus": "audio/ogg"}


def _raise_api_error(name: str, code: int, message: str) -> None:
    if code in _TRANSIENT_CODES:
        raise ProviderTransient(name, f"code {code}: {message}", status=200)
    if code in _AUTH_CODES:
        raise ProviderRejected(name, f"code {code}: {message}", status=200, reason="auth")
    raise ProviderRejected(name, f"code {code}: {message}", status=200, reason="request")


def _speech_rate(speed: object) -> int:
    try:
        value = float(speed)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        value = 1.0
    return max(-50, min(100, round((value - 1.0) * 100)))


class DoubaoTTSAdapter:
    name = "doubao"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.key_fn = key_fn
        self.client = make_async_client(
            endpoint.base_url or DEFAULT_BASE_URL, timeout_s=endpoint.timeout_s, transport=transport
        )

    def _auth(self, resource_id: str) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
        return {
            "X-Api-Key": key,
            "X-Api-Resource-Id": resource_id,
            "X-Api-Request-Id": str(uuid.uuid4()),
        }

    async def generate(
        self,
        spec: MediaModelSpec,
        req: GenerationRequest,
        options: Mapping[str, Any],
        count: int,
        on_progress: ProgressFn,
        timeout_s: float,
    ) -> AdapterOutput:
        fmt = str(options.get("response_format") or "mp3")
        headers = self._auth(spec.api_model)
        body: dict[str, Any] = {
            "req_params": {
                "text": req.prompt.text,
                "speaker": options.get("voice") or "zh_female_vv_uranus_bigtts",
                "audio_params": {
                    "format": fmt,
                    "sample_rate": 24000,
                    "speech_rate": _speech_rate(options.get("speed", 1.0)),
                    "loudness_rate": 0,
                },
            }
        }
        emit(on_progress, Progress(stage="submitted", done=0, total=1))
        resp = await aguarded(
            self.name, lambda: self.client.post(TTS_PATH, json=body, headers=headers, timeout=timeout_s)
        )
        raise_for_status(resp, self.name)
        emit(on_progress, Progress(stage="downloading", done=0, total=1))
        fragments: list[str] = []
        text_words: int | None = None
        for line in resp.text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError as exc:
                raise ProviderRejected(
                    self.name, f"undecodable stream line: {line[:100]}", status=200, reason="invalid_response"
                ) from exc
            code = event.get("code")
            if isinstance(code, int) and code != 0:
                _raise_api_error(self.name, code, str(event.get("message") or ""))
            if isinstance(event.get("data"), str) and event["data"]:
                fragments.append(event["data"])
            usage = event.get("usage")
            if isinstance(usage, Mapping) and isinstance(usage.get("text_words"), int):
                text_words = usage["text_words"]
        if not fragments:
            raise ProviderRejected(
                self.name, "stream carried no audio fragments", status=200, reason="invalid_response"
            )
        raw = base64.b64decode("".join(fragments))
        blob = GeneratedBlob(
            data=raw,
            mime=sniff_mime(raw) or _AUDIO_MIME.get(fmt, "audio/mpeg"),
            provider_meta={"speaker": body["req_params"]["speaker"], "text_words": text_words},
        )
        emit(on_progress, Progress(stage="downloading", done=1, total=1))
        cost = None
        unit_price = spec.price.usd_micros_per_unit
        if text_words is not None and unit_price is not None:
            cost = text_words * unit_price
        return AdapterOutput(blobs=[blob], cost_usd_micros=cost)

    async def ping(self) -> Availability:
        """无轻量探活端点：有 key 即视为可用（unverified），无 key 报 missing_key。"""
        now = datetime.now(UTC)
        try:
            self._auth("seed-tts-2.0")
        except ProviderUnavailable as exc:
            return Availability(ok=False, detail=exc.reason, checked_at=now)
        except ProviderFailure:
            return Availability(ok=False, detail="unreachable", checked_at=now)
        return Availability(ok=True, detail="unverified", checked_at=now)

    def list_models(self) -> list[MediaModelSpec]:
        return list(MODELS)

    async def aclose(self) -> None:
        await self.client.aclose()


# 音色举例，以控制台音色列表为准
_TTS_OPTIONS: dict[str, OptionSpec] = {
    "voice": OptionSpec(
        kind="enum",
        values=(
            "zh_female_vv_uranus_bigtts",
            "zh_male_dayi_uranus_bigtts",
            "zh_female_gaolengyujie_moon_bigtts",
            "zh_male_wennuanahu_moon_bigtts",
        ),
        default="zh_female_vv_uranus_bigtts",
    ),
    "speed": OptionSpec(kind="float", min=0.25, max=4.0, default=1.0),
    "response_format": OptionSpec(kind="enum", values=("mp3", "wav", "ogg_opus"), default="mp3"),
}

MODELS: tuple[MediaModelSpec, ...] = (
    MediaModelSpec(
        id="doubao:seed-tts-2.0",
        provider="doubao",
        modality=Modality.audio,
        capabilities=frozenset({"text_to_speech"}),
        options=_TTS_OPTIONS,
        price=PriceRule(unit=Unit.character, usd_micros_per_unit=_USD_MICROS_PER_CHARACTER),
        max_count=1,
        meta={
            "pricing_checked_at": "2026-10-14",
            "source": "https://docs.volcengine.com/docs/6561/1359370",
            "cny_per_10k_characters": "3（豆包语音合成模型 2.0，后付费）",
        },
    ),
)
