"""Application configuration: workspace, storage, module settings and the HTTP server section."""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fireside_kernel.config import fireside_home, load_config
from fireside_kernel.net import hostname_of, lan_address
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fireside.access.config import AccessConfig, PreferencesConfig
from fireside.agents.config import AgentsConfig
from fireside.authoring.config import AuthoringConfig
from fireside.llm.config import LlmConfig
from fireside.media.config import MediaConfig
from fireside.play.config import PlayConfig
from fireside.world.config import CollabConfig

logger = logging.getLogger(__name__)

#: Release builds copy the frontend into the HTTP server package (scripts/build_release.sh).
BUNDLED_STATIC_DIR = Path(__file__).parent.parent / "server" / "static"


class RealtimeConfig(BaseModel):
    """WebSocket queue, heartbeat and retention settings."""

    ring_size: int = Field(default=500, description="Number of recent frames retained per topic")
    ring_ttl_s: float = Field(default=600, description="Retention period for replay frames and authoring replies")
    heartbeat_s: float = 20
    queue_max: int = Field(default=256, description="Maximum outbound frames queued per connection")
    usage_coalesce_s: float = 1.0
    draft_interval_s: float = Field(
        default=0.06, ge=0, description="Minimum interval between draft updates from the same seat"
    )
    auth_timeout_s: float = Field(default=10, description="Authentication deadline after opening a connection")
    max_subscriptions: int = Field(default=32, description="Maximum subscriptions per connection")
    room_idle_grace_s: float = Field(
        default=120,
        ge=0,
        description="How long a table's AI runtime stays loaded once nobody watches the table and its work has ended",
    )
    allowed_origins: list[str] = Field(
        default_factory=list,
        description="Additional browser origins allowed for WebSocket connections and write requests",
    )


class TasksConfig(BaseModel):
    max_workers: int = 8
    shutdown_grace_s: float = 5.0


class ServerConfig(BaseModel):
    bind: str = "127.0.0.1"
    port: int = 8000
    token: str | None = Field(default=None, description="Required when listening on a non-loopback address")
    static_dir: str | None = Field(
        default=None, description="Frontend build directory (defaults to the bundled static directory)"
    )
    max_upload_mb: int = 20
    debug: bool = False
    expose_llm_calls_header: bool = True
    claim_rate_per_minute: int = Field(default=10, ge=1)
    preview_rate_per_minute: int = Field(
        default=30,
        ge=1,
        description="Maximum invite preview requests per source address per minute",
    )
    auth_rate_per_minute: int = Field(
        default=30,
        ge=1,
        description="Maximum distinct failed credentials per source address per minute",
    )
    allowed_hosts: list[str] = Field(
        default_factory=list,
        description="Additional hostnames accepted in Host and Origin, including public reverse-proxy names",
    )
    realtime: RealtimeConfig = Field(default_factory=RealtimeConfig)
    tasks: TasksConfig = Field(default_factory=TasksConfig)

    @field_validator("token", mode="before")
    @classmethod
    def _token_as_text(cls, value: object) -> object:
        return str(value) if isinstance(value, (int, float)) else value

    @property
    def static_path(self) -> Path:
        """The configured frontend build directory, or the one bundled with the server."""
        return Path(self.static_dir) if self.static_dir else BUNDLED_STATIC_DIR


class DebugConfig(BaseModel):
    keep_prompts: bool = False


class StorageConfig(BaseModel):
    db_path: str | None = Field(default=None, description="Database path (defaults to $FIRESIDE_HOME/fireside.db)")
    blobs_dir: str | None = None
    auto_migrate: bool = True


class FiresideConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    home: str | None = Field(default=None, description="Data directory (defaults to $FIRESIDE_HOME or ~/.fireside)")
    model: str | None = Field(default=None, description="Force all calls to one model. Use test for offline execution.")
    server: ServerConfig = Field(default_factory=ServerConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    preferences: PreferencesConfig = Field(default_factory=PreferencesConfig)
    debug: DebugConfig = Field(default_factory=DebugConfig)
    llm: LlmConfig = Field(default_factory=LlmConfig)
    media: MediaConfig = Field(default_factory=MediaConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    authoring: AuthoringConfig = Field(default_factory=AuthoringConfig)
    play: PlayConfig = Field(default_factory=PlayConfig)
    collab: CollabConfig = Field(default_factory=CollabConfig)
    access: AccessConfig = Field(default_factory=AccessConfig)

    @model_validator(mode="after")
    def validate_model_references(self) -> FiresideConfig:
        if self.model:
            self.llm.model = self.model
        forced = self.llm.model
        if not self.llm.test_mode and not forced and not self.llm.slots.default:
            raise ValueError("llm.slots.default: declare a default model, or set model: test for offline execution")
        known = {"test:default", *self.llm.models}
        if forced and forced != "test" and forced not in known:
            raise ValueError(f"model: unknown configured model {forced!r}; declare it under llm.models")
        for role, template in self.agents.roles.items():
            if template.model and template.model not in known:
                raise ValueError(
                    f"agents.roles.{role}.model: unknown configured model {template.model!r}; "
                    "declare it under llm.models"
                )
        return self

    @property
    def home_path(self) -> Path:
        return fireside_home(self.home)


def load_settings(
    paths: Sequence[str | Path] | None = None,
    *,
    home: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> FiresideConfig:
    """Load YAML and environment overrides; operational settings are never restored from the database."""
    ov = dict(overrides or {})
    if home is not None:
        ov.setdefault("home", str(home))
    if os.environ.get("FIRESIDE_MODEL"):
        ov["model"] = os.environ["FIRESIDE_MODEL"]
    cfg = load_config(FiresideConfig, paths, home=home, overrides=ov or None)
    # Prefer the access token from configuration or FIRESIDE_ACCESS__TOKEN.
    # FIRESIDE_TOKEN is the next fallback, followed by the server token.
    env_token = os.environ.get("FIRESIDE_TOKEN")
    token = cfg.access.token or env_token or cfg.server.token
    cfg.access.token = token or None
    cfg.server.token = token or None
    if cfg.debug.keep_prompts:
        cfg.llm.keep_prompts = True
    cfg.access._base_url_explicit = bool(cfg.access.public_base_url)
    if not cfg.access.public_base_url:
        host = hostname_of(cfg.server.bind)
        if host in ("0.0.0.0", "::", "[::]", ""):  # noqa: S104 - This host is used for invite URLs, not a listen socket.
            # Advertise the LAN address when listening on all interfaces.
            host = lan_address() or "127.0.0.1"
        cfg.access.public_base_url = f"http://{host}:{cfg.server.port}"
    logger.info(
        "fireside config loaded home=%s model=%s bind=%s:%d",
        cfg.home_path,
        cfg.model or cfg.llm.model,
        cfg.server.bind,
        cfg.server.port,
    )
    return cfg


TEMPLATE_YAML = """# Fireside local configuration. FIRESIDE_<SECTION>__<KEY> overrides YAML.
server:
  bind: 127.0.0.1
  port: 8000
  max_upload_mb: 20
preferences:
  theme: system
  currency: CNY
  fx_rate: 7.2
  language: zh-CN
# Offline by default. See backend/config.example.yaml for explicit real providers and models.
model: test
llm: {}
debug:
  keep_prompts: false
"""


def write_template(home: Path) -> Path | None:
    target = home / "config.yaml"
    if target.exists():
        return None
    home.mkdir(parents=True, exist_ok=True)
    target.write_text(TEMPLATE_YAML, encoding="utf-8")
    logger.info("configuration template written to %s", target)
    return target
