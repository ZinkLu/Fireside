"""API 载荷。领域模型直接复用（前端 src/domain 与之对齐）。"""

from pydantic import BaseModel, Field
from fireside_channel import Channel, Message, Seat
from fireside_rehearsal import Act
from fireside_rehearsal.settings import ModelInfo
from fireside_timeline import Branch
from fireside_world import CharacterProfile, World


class RunActRequest(BaseModel):
    direction: str
    model: str | None = None  # pydantic-ai 模型标识；None 用服务端默认
    rounds: int = Field(default=2, ge=1, le=4)  # 每幕每角色的发言轮数


class BranchCreateRequest(BaseModel):
    from_act_id: str | None = None
    name: str


class ActView(BaseModel):
    act: Act
    messages: list[Message]


class TimelineView(BaseModel):
    branch: Branch
    entries: list[ActView]  # 已定稿的幕，按 lineage 顺序
    draft: ActView | None  # 未定稿的草稿幕


class ChannelBundle(BaseModel):
    world: World
    channel: Channel
    characters: list[CharacterProfile]
    seats: list[Seat]
    branches: list[Branch]
    canon_branch_id: str | None


class ModelsResponse(BaseModel):
    default: str
    models: list[ModelInfo]
