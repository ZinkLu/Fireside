"""根配置模型：汇总各包的配置段（全部是 Pydantic 模型，字段都有缺省值）。

加载：``fireside_kernel.config.load_config(FiresideConfig, paths)``——Dynaconf 依次合并多个 YAML 文件，
再叠加 ``FIRESIDE_<SECTION>__<KEY>`` 环境变量。YAML 顶层键即本模型的字段名（``import`` 段写作 ``import:``）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from fireside_access.config import AccessConfig
from fireside_adjudication.config import AdjudicationConfig
from fireside_agents.config import AgentsConfig
from fireside_authoring.config import AuthoringConfig
from fireside_channel.config import ChannelConfig
from fireside_export.config import ExportConfig
from fireside_import.config import ImportConfig
from fireside_insight.config import InsightConfig
from fireside_kernel.config import collect_config_files, fireside_home, load_config
from fireside_llm.config import LlmConfig
from fireside_media.config import MediaConfig
from fireside_mediagen.config import MediagenConfig
from fireside_memory.config import MemoryConfig
from fireside_rehearsal.config import RehearsalConfig
from fireside_theme.config import ThemeConfig
from fireside_world.config import WorldConfig
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class RealtimeConfig(BaseModel):
    """实时推送（一个标签页一条 WebSocket，30-contracts/02-realtime.md）。"""

    ring_size: int = Field(default=500, description="每个话题保留最近多少帧，供断线续传")
    ring_ttl_s: float = Field(default=600, description="帧在续传缓冲里保留多久；创作助手回复的状态也保留这么久")
    heartbeat_s: float = 20
    queue_max: int = Field(default=256, description="单条连接待发帧的上限；超出即断开，由客户端带游标重连")
    usage_coalesce_s: float = 1.0
    draft_interval_s: float = Field(
        default=0.06, ge=0, description="模型边写边显示的稿纸块（block.draft）同一块两帧的最短间隔；0 = 每段都发"
    )
    auth_timeout_s: float = Field(default=10, description="连接建立后多久内必须发来认证消息")
    max_subscriptions: int = Field(default=32, description="单条连接最多同时订阅的话题数")
    allowed_origins: list[str] = Field(
        default_factory=list, description="同源之外允许连接的页面来源（如 https://example.com）；缺省只接受同源页面"
    )


class TasksConfig(BaseModel):
    max_workers: int = 8
    shutdown_grace_s: float = 5.0


class ServerConfig(BaseModel):
    bind: str = "127.0.0.1"
    port: int = 8000
    token: str | None = Field(default=None, description="非回环绑定时必填（FIRESIDE_SERVER__TOKEN）")
    static_dir: str | None = Field(default=None, description="前端构建产物目录；缺省包内 static/")
    max_upload_mb: int = 20
    debug: bool = False
    expose_llm_calls_header: bool = True
    claim_rate_per_minute: int = 10
    realtime: RealtimeConfig = Field(default_factory=RealtimeConfig)
    tasks: TasksConfig = Field(default_factory=TasksConfig)


class PolicyConfig(BaseModel):
    """安装级策略开关（05-cross-cutting.md §5）。剧本设置中同名字段可覆盖 parallel_limit / quote_before_run。"""

    import_allow_pdf: bool = False
    parallel_limit: int = 2
    quote_before_run: bool = True
    trpg_enabled: bool = True
    media_generation_enabled: bool = True


class PreferencesConfig(BaseModel):
    """偏好的缺省值；用户改动写入 settings 表（GET/PUT /settings/preferences）。"""

    theme: str = "system"
    currency: Literal["CNY", "USD"] = "CNY"
    fx_rate: float = 7.2
    language: str = "zh-CN"
    display_name: str = "我"
    avatar_ref: str | None = None


class DebugConfig(BaseModel):
    keep_prompts: bool = False
    deterministic_dice: bool = False


class StorageConfig(BaseModel):
    db_path: str | None = Field(default=None, description="缺省 $FIRESIDE_HOME/fireside.db；':memory:' 用于测试")
    blobs_dir: str | None = None
    auto_migrate: bool = True


class FiresideConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    home: str | None = Field(default=None, description="数据目录；缺省 $FIRESIDE_HOME 或 ~/.fireside")
    model: str | None = Field(default=None, description="FIRESIDE_MODEL=test：全部走离线测试提供方")
    server: ServerConfig = Field(default_factory=ServerConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    policy: PolicyConfig = Field(default_factory=PolicyConfig)
    preferences: PreferencesConfig = Field(default_factory=PreferencesConfig)
    theme: ThemeConfig = Field(default_factory=ThemeConfig)
    debug: DebugConfig = Field(default_factory=DebugConfig)
    llm: LlmConfig = Field(default_factory=LlmConfig)
    mediagen: MediagenConfig = Field(default_factory=MediagenConfig)
    media: MediaConfig = Field(default_factory=MediaConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    authoring: AuthoringConfig = Field(default_factory=AuthoringConfig)
    insight: InsightConfig = Field(default_factory=InsightConfig)
    rehearsal: RehearsalConfig = Field(default_factory=RehearsalConfig)
    channel: ChannelConfig = Field(default_factory=ChannelConfig)
    world: WorldConfig = Field(default_factory=WorldConfig)
    export: ExportConfig = Field(default_factory=ExportConfig)
    import_: ImportConfig = Field(default_factory=ImportConfig, alias="import")
    access: AccessConfig = Field(default_factory=AccessConfig)
    adjudication: AdjudicationConfig = Field(default_factory=AdjudicationConfig)

    @property
    def home_path(self) -> Path:
        return fireside_home(self.home)


def load_settings(
    paths: Sequence[str | Path] | None = None,
    *,
    home: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> FiresideConfig:
    """加载根配置。``home`` 决定缺省 YAML 位置（``$HOME/config.yaml``、``config.d/``）与数据目录。"""
    ov = dict(overrides or {})
    if home is not None:
        ov.setdefault("home", str(home))
    cfg = load_config(FiresideConfig, paths, home=home, overrides=ov or None)
    saved_providers = cfg.home_path / "provider-settings.yaml"
    if saved_providers.is_file():
        files = collect_config_files(paths, home=home)
        cfg = load_config(FiresideConfig, [*files, saved_providers], home=home, overrides=ov or None)
    # 衍生：模型 = test 时各网关一起切；安装级策略同步到包级配置
    if cfg.model and not cfg.llm.model:
        cfg.llm.model = cfg.model
    if cfg.model and hasattr(cfg.mediagen, "model") and not getattr(cfg.mediagen, "model", None):
        try:
            cfg.mediagen.model = cfg.model  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            logger.debug("mediagen config has no model field")
    cfg.import_.allow_pdf = cfg.import_.allow_pdf or cfg.policy.import_allow_pdf
    cfg.rehearsal.parallel_limit = cfg.policy.parallel_limit
    if cfg.server.token and not cfg.access.token:
        cfg.access.token = cfg.server.token
    if cfg.debug.deterministic_dice:
        cfg.rehearsal.deterministic_dice = True
    if cfg.debug.keep_prompts:
        cfg.llm.keep_prompts = True
    cfg.access.public_base_url = cfg.access.public_base_url or f"http://{cfg.server.bind}:{cfg.server.port}"
    logger.info(
        "fireside config loaded home=%s model=%s bind=%s:%d",
        cfg.home_path,
        cfg.model or cfg.llm.model,
        cfg.server.bind,
        cfg.server.port,
    )
    return cfg


def save_provider_settings(config: FiresideConfig) -> Path:
    """只写端点配置；原始 YAML 和 secrets.yaml 独立保留。临时文件原子替换。"""
    import os
    import tempfile

    import yaml

    target = config.home_path / "provider-settings.yaml"
    config.home_path.mkdir(parents=True, exist_ok=True)
    payload = {
        "llm": {"providers": config.llm.providers.model_dump(mode="json")},
        "mediagen": {"providers": config.mediagen.providers.model_dump(mode="json")},
    }
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=config.home_path, prefix=".providers-", delete=False) as handle:
            temporary = Path(handle.name)
            yaml.safe_dump(payload, handle, allow_unicode=True, sort_keys=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    logger.info("provider endpoints saved to %s", target)
    return target


TEMPLATE_YAML = """\
# Fireside 配置（YAML，可拆成多个文件覆盖：$FIRESIDE_HOME/config.yaml → config.d/*.yaml → ./config/*.yaml；
# 或用 FIRESIDE_CONFIG 指定文件 / 目录列表；环境变量 FIRESIDE_<SECTION>__<KEY> 最后覆盖）
server:
  bind: 127.0.0.1
  port: 8000
  max_upload_mb: 20
policy:
  import_allow_pdf: false
  parallel_limit: 2
  quote_before_run: true
  trpg_enabled: true
  media_generation_enabled: true
preferences:
  theme: system
  currency: CNY
  fx_rate: 7.2
  language: zh-CN
# llm 只管"连得上"：提供方、端点、限流。用哪个模型在界面上选：
#   设置 · 缺省模型（缺省 / 便宜 / 嵌入）与 设置 · Agent 角色模板；每部剧本的 Agent 页面还能再覆盖。
# 需要时把下一行的 {} 换成具体设置，例如：
#   llm:
#     model: test        # 开发 / CI：强制所有调用走离线测试模型；也可用环境变量 FIRESIDE_MODEL=test
#     providers:
#       compatible: [{name: ollama, base_url: "http://127.0.0.1:11434/v1"}]
llm: {}
debug:
  keep_prompts: false
# 密钥不写在这里：放在 $FIRESIDE_HOME/secrets.yaml（0600）或环境变量 ANTHROPIC_API_KEY / OPENAI_API_KEY
"""


def write_template(home: Path) -> Path | None:
    target = home / "config.yaml"
    if target.exists():
        return None
    home.mkdir(parents=True, exist_ok=True)
    target.write_text(TEMPLATE_YAML, encoding="utf-8")
    logger.info("configuration template written to %s", target)
    return target
