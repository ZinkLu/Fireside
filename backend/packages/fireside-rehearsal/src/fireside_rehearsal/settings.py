"""模型选择。成本策略（PRD §13.3）：便宜模型跑发散，贵模型跑命门幕。

开源语境下成本落在用户自己的 API key 上（§13.3），所以模型必须可选、可自填；
目录只是引导，任何 pydantic-ai 模型标识（provider:model）都接受。
"""

import os

from pydantic import BaseModel
from pydantic_ai.models import Model

DEFAULT_MODEL_ENV = "FIRESIDE_MODEL"
DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"


class ModelInfo(BaseModel):
    id: str  # pydantic-ai 模型标识
    label: str
    provider: str
    key_env: str  # 需要的环境变量
    configured: bool  # 对应 key 是否已配置


_CATALOG: list[tuple[str, str, str, str]] = [
    ("anthropic:claude-sonnet-5-5", "Claude Sonnet 5.5", "anthropic", "ANTHROPIC_API_KEY"),
    ("anthropic:claude-haiku-4-5-20251001", "Claude Haiku 4.5（便宜，跑发散）", "anthropic", "ANTHROPIC_API_KEY"),
    ("anthropic:claude-opus-5-5", "Claude Opus 5.5（贵，跑命门幕）", "anthropic", "ANTHROPIC_API_KEY"),
    ("openai:gpt-5", "GPT-5", "openai", "OPENAI_API_KEY"),
    ("openai:gpt-5-mini", "GPT-5 mini（便宜）", "openai", "OPENAI_API_KEY"),
]


def available_models() -> list[ModelInfo]:
    return [
        ModelInfo(id=id, label=label, provider=provider, key_env=key_env, configured=bool(os.environ.get(key_env)))
        for id, label, provider, key_env in _CATALOG
    ]


# 按名字注册的模型实例（测试里注入 FunctionModel 等脚本化模型；也可用于本地模型适配）。
_REGISTRY: dict[str, Model] = {}


def register_model(name: str, model: Model) -> None:
    _REGISTRY[name] = model


def model_name(override: str | None = None) -> str:
    """模型标识。优先级：调用方指定 > FIRESIDE_MODEL 环境变量 > 默认。"""
    return override or os.environ.get(DEFAULT_MODEL_ENV) or DEFAULT_MODEL


def resolve_model(override: str | None = None) -> str | Model:
    """交给 pydantic-ai 的模型：注册过的实例，或 provider:model 标识。"""
    name = model_name(override)
    return _REGISTRY.get(name, name)
