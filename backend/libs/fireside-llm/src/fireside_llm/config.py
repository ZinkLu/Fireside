"""``llm:`` 配置段（02-llm.md；CONVENTIONS §1.2）。所有字段有缺省值。"""

from __future__ import annotations

from pydantic import BaseModel, Field

TEST_MODEL_ID = "test:default"
TEST_EMBED_MODEL_ID = "test:embed"


class ProviderEndpoint(BaseModel):
    base_url: str = ""
    timeout_s: float = 120.0
    max_concurrency: int | None = None  # None → limits.per_provider_concurrency
    api_version: str | None = None  # anthropic-version 等


class CompatibleEndpoint(BaseModel):
    """OpenAI 兼容端点（Ollama / LM Studio / vLLM / llama.cpp server）。"""

    name: str = "local"
    base_url: str = "http://127.0.0.1:11434/v1"
    timeout_s: float = 300.0
    max_concurrency: int | None = None
    discover: bool = True  # 启动 / 刷新时 GET /models 登记为 local 模型
    models: list[str] = Field(default_factory=list)  # 额外静态登记的模型名
    context_window: int = 32_768
    max_output_tokens: int = 4096
    json_schema: bool = False  # 端点是否支持 response_format=json_schema
    embeddings: bool = False


class ProvidersConfig(BaseModel):
    anthropic: ProviderEndpoint = Field(
        default_factory=lambda: ProviderEndpoint(base_url="https://api.anthropic.com", api_version="2023-06-01")
    )
    openai: ProviderEndpoint = Field(default_factory=lambda: ProviderEndpoint(base_url="https://api.openai.com/v1"))
    compatible: list[CompatibleEndpoint] = Field(default_factory=list)


class RoutingConfig(BaseModel):
    purpose_tier: dict[str, str] = Field(default_factory=dict)  # 覆盖缺省表（purposes.DEFAULT_PURPOSE_TIER）
    tier_model: dict[str, str] = Field(
        default_factory=lambda: {
            "strong": "anthropic:claude-opus-4-5",
            "standard": "anthropic:claude-sonnet-4-5",
            "cheap": "anthropic:claude-haiku-4-5",
            "local": "",
        }
    )
    key_act_upgrade: list[str] | None = None  # None → 缺省 {actor_turn, director_instruct, narrator, summary}
    prefer_local: bool = False
    fallbacks: dict[str, list[str]] = Field(default_factory=dict)
    embed_model: str = "openai:text-embedding-3-small"


class LimitsConfig(BaseModel):
    per_provider_concurrency: int = 4
    default_timeout_s: float = 120.0
    default_max_output_tokens: int = 4096
    embed_batch_size: int = 64
    availability_ttl_s: float = 60.0


class RetryConfig(BaseModel):
    max_retries: int = 3
    base_delay_s: float = 1.0
    jitter: float = 0.2
    max_retry_after_s: float = 30.0


class ModelOverride(BaseModel):
    """``llm.models."<id>"``：覆盖内置条目的价格 / 档位 / 窗口，或新增条目。"""

    provider: str | None = None
    model_name: str | None = None
    tier: str | None = None
    context_window: int | None = None
    price_in: int | None = None
    price_out: int | None = None
    capabilities: list[str] | None = None
    max_output_tokens: int | None = None
    local: bool | None = None


class TestModelConfig(BaseModel):
    __test__ = False  # pytest 不要收集
    replay_path: str | None = None


class LlmConfig(BaseModel):
    model: str | None = None  # "test" → 每个档位都走 test:default；其它模型 id → 每个档位都走它
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    routing: RoutingConfig = Field(default_factory=RoutingConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    models: dict[str, ModelOverride] = Field(default_factory=dict)
    test: TestModelConfig = Field(default_factory=TestModelConfig)
    keep_prompts: bool = False
    prompts_dir: str | None = None  # 缺省 $FIRESIDE_HOME/logs/prompts

    @property
    def test_mode(self) -> bool:
        return (self.model or "").strip().lower() in ("test", TEST_MODEL_ID)
