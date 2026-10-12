"""``mediagen:`` 配置段。所有字段有缺省值。"""

from __future__ import annotations

from fireside_llm.config import ProviderEndpoint
from pydantic import BaseModel, Field

TEST_IMAGE_MODEL = "test:image"
TEST_AUDIO_MODEL = "test:audio"
TEST_SPEECH_MODEL = "test:speech"


class ComfyUIEndpoint(BaseModel):
    name: str = "local"
    base_url: str = "http://127.0.0.1:8188"
    workflows_dir: str | None = None  # 缺省 $FIRESIDE_HOME/comfyui
    timeout_s: float = 300.0
    max_concurrency: int | None = None


class MediaProvidersConfig(BaseModel):
    plugins: dict[str, ProviderEndpoint] = Field(default_factory=dict)
    openai: ProviderEndpoint = Field(default_factory=lambda: ProviderEndpoint(base_url="https://api.openai.com/v1"))
    openrouter: ProviderEndpoint = Field(
        default_factory=lambda: ProviderEndpoint(base_url="https://openrouter.ai/api/v1")
    )
    stability: ProviderEndpoint = Field(default_factory=lambda: ProviderEndpoint(base_url="https://api.stability.ai"))
    replicate: ProviderEndpoint = Field(
        default_factory=lambda: ProviderEndpoint(base_url="https://api.replicate.com/v1")
    )
    elevenlabs: ProviderEndpoint = Field(default_factory=lambda: ProviderEndpoint(base_url="https://api.elevenlabs.io"))
    comfyui: list[ComfyUIEndpoint] = Field(default_factory=list)


class MediaRoutingConfig(BaseModel):
    purpose_model: dict[str, str] = Field(default_factory=dict)  # 空 / 缺 = 目录中首个可用
    prefer_local: bool = True
    fallbacks: dict[str, list[str]] = Field(default_factory=dict)


class MediaLimitsConfig(BaseModel):
    per_provider_concurrency: int = 2
    image_timeout_s: float = 120.0
    audio_timeout_s: float = 300.0
    poll_interval_s: float = 2.0
    max_reference_mb: float = 10.0
    availability_ttl_s: float = 60.0


class MediaRetryConfig(BaseModel):
    max_retries: int = 2
    base_delay_s: float = 2.0
    jitter: float = 0.2
    max_retry_after_s: float = 60.0


class MediaOptionOverride(BaseModel):
    kind: str = "str"
    values: list[object] | None = None
    min: float | None = None
    max: float | None = None
    default: object | None = None


class MediaModelOverride(BaseModel):
    provider: str | None = None
    modality: str | None = None
    model_name: str | None = None
    capabilities: list[str] | None = None
    options: dict[str, MediaOptionOverride] | None = None
    unit: str | None = None
    usd_micros_per_unit: int | None = None
    price_by_option: dict[str, int] | None = None
    local: bool | None = None
    max_count: int | None = None


class MediagenConfig(BaseModel):
    load_entry_points: bool = True
    model: str | None = None  # "test" → 所有用途走 test:image / test:audio（配音走 test:speech）
    providers: MediaProvidersConfig = Field(default_factory=MediaProvidersConfig)
    routing: MediaRoutingConfig = Field(default_factory=MediaRoutingConfig)
    limits: MediaLimitsConfig = Field(default_factory=MediaLimitsConfig)
    retry: MediaRetryConfig = Field(default_factory=MediaRetryConfig)
    models: dict[str, MediaModelOverride] = Field(default_factory=dict)

    @property
    def test_mode(self) -> bool:
        return (self.model or "").strip().lower() == "test"
