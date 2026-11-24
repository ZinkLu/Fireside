"Agent templates, execution engines, tools and traces."

from fireside_agents.config import AgentsConfig
from fireside_agents.drafts import field_projector, parse_partial
from fireside_agents.host import AgentHost
from fireside_agents.instance import AgentInstance, InstanceResult
from fireside_agents.loop import AgentLoop, LoopCapture, LoopRequest, LoopResult, LoopTool
from fireside_agents.loops import KNOWN_LOOPS, LoopInfo, LoopStatus, build_loop, loop_available, probe_loop
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_agents.model import ROLES, AgentRole, AgentTemplate, AgentTrace, LoopName, ToolCallRecord
from fireside_agents.ports import TraceSink
from fireside_agents.tool_host import ToolHost, ToolReply
from fireside_agents.tools import TurnDeps, define_tool

__all__ = [
    "KNOWN_LOOPS",
    "ROLES",
    "AgentHost",
    "AgentInstance",
    "AgentLoop",
    "AgentRole",
    "AgentTemplate",
    "AgentTrace",
    "AgentsConfig",
    "InstanceResult",
    "LoopCapture",
    "LoopInfo",
    "LoopName",
    "LoopRequest",
    "LoopResult",
    "LoopStatus",
    "LoopTool",
    "PydanticAiLoop",
    "ToolCallRecord",
    "ToolHost",
    "ToolReply",
    "TraceSink",
    "TurnDeps",
    "build_loop",
    "define_tool",
    "field_projector",
    "loop_available",
    "parse_partial",
    "probe_loop",
]
