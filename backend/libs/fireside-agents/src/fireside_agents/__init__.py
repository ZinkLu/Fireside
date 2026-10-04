"""fireside-agents：Agent 实例（design/10-backend/20-agents.md）。

每个 Agent 是一个实例：持久化档案（世界观、口吻、工具、内心独白策略）+ 每次调用现场组装的 pydantic-ai ``Agent``。
内心独白是一个工具（另起一次只吃角色视角上下文的模型调用），不用模型的 thinking。
"""

from fireside_agents.config import AgentsConfig
from fireside_agents.contracts import SeatInfo, StateDigest, TurnHints
from fireside_agents.host import AgentHost
from fireside_agents.instance import AgentInstance, InstanceResult
from fireside_agents.model import (
    DEFAULT_TOOLS,
    ROLES,
    STORY_ROLES,
    TOOL_PERSPECTIVE,
    AgentProfile,
    AgentRole,
    AgentTrace,
    MonologuePolicy,
    StoryRole,
    ToolCallRecord,
    default_profile,
    validate_profile,
)
from fireside_agents.monologue import InnerContext, InnerVoice
from fireside_agents.ports import AuthorLens, ProfileSource, SeatLens, TraceSink
from fireside_agents.tools import TurnDeps

__all__ = [
    "DEFAULT_TOOLS",
    "ROLES",
    "STORY_ROLES",
    "TOOL_PERSPECTIVE",
    "AgentHost",
    "AgentInstance",
    "AgentProfile",
    "AgentRole",
    "AgentTrace",
    "AgentsConfig",
    "AuthorLens",
    "InnerContext",
    "InnerVoice",
    "InstanceResult",
    "MonologuePolicy",
    "ProfileSource",
    "SeatInfo",
    "SeatLens",
    "StateDigest",
    "StoryRole",
    "ToolCallRecord",
    "TraceSink",
    "TurnDeps",
    "TurnHints",
    "default_profile",
    "validate_profile",
]
