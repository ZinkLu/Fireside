"""``llm:`` 配置段（02-llm.md；CONVENTIONS §1.2）。所有字段有缺省值。

这一层只管"连得上"：提供方、端点、密钥、限流与重试。用哪个模型由 Agent 档案（20-agents.md）与
设置页的缺省模型（``ModelDefaults``，存在 settings 表里）决定，不在 YAML 里（D-057）。
"""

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
    plugins: dict[str, ProviderEndpoint] = Field(default_factory=dict)
    anthropic: ProviderEndpoint = Field(
        default_factory=lambda: ProviderEndpoint(base_url="https://api.anthropic.com", api_version="2023-06-01")
    )
    openai: ProviderEndpoint = Field(default_factory=lambda: ProviderEndpoint(base_url="https://api.openai.com/v1"))
    compatible: list[CompatibleEndpoint] = Field(default_factory=list)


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


class ModelsDevConfig(BaseModel):
    """模型资料来源 models.dev（02-llm.md §4.2）：随发行版附快照；只有设置页手动更新时才联网。"""

    url: str = "https://models.dev/api.json"
    timeout_s: float = 30.0
    cache_path: str | None = None  # 缺省 $FIRESIDE_HOME/cache/models-dev.json


class TestModelConfig(BaseModel):
    __test__ = False  # pytest 不要收集
    replay_path: str | None = None


class LlmConfig(BaseModel):
    load_entry_points: bool = True
    model: str | None = None  # 强制模型（开发 / CI）："test" → 一律 test:default；其它模型 id → 一律走它
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    models: dict[str, ModelOverride] = Field(default_factory=dict)
    models_dev: ModelsDevConfig = Field(default_factory=ModelsDevConfig)
    test: TestModelConfig = Field(default_factory=TestModelConfig)
    keep_prompts: bool = False
    prompts_dir: str | None = None  # 缺省 $FIRESIDE_HOME/logs/prompts

    @property
    def test_mode(self) -> bool:
        return (self.model or "").strip().lower() in ("test", TEST_MODEL_ID)


class ModelDefaults(BaseModel):
    """设置页的缺省模型（settings 表 ``model_defaults``）。空串 = 自动：从有密钥的提供方里按目录分档挑一个。"""

    default: str = Field("", description="没有 Agent 指定模型时的缺省模型")
    cheap: str = Field("", description="分类、提炼等轻活用的模型")
    embed: str = Field("", description="向量检索用的嵌入模型")
