"""API 载荷。领域模型直接复用（前端 src/domain 与之对齐）。"""

from typing import Literal

from fireside_channel import Channel, Message, Mode, Occupant, Seat
from fireside_rehearsal import Act
from fireside_rehearsal.settings import ModelInfo
from fireside_timeline import Branch
from fireside_world import CharacterProfile, Fact, World
from pydantic import BaseModel, Field

# ---- 世界 / 角色 / 剧本 ----


class WorldCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""


class WorldUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class CharacterCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    persona: str = ""


class CharacterUpdateRequest(BaseModel):
    name: str | None = None
    persona: str | None = None


class ChannelCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    mode: Mode = Mode.SCREENWRITER
    character_ids: list[str] = Field(default_factory=list)  # 入席的角色，按席位顺序


class SeatUpdateRequest(BaseModel):
    occupant: Occupant | None = None
    player_persona: str | None = None


class SeatCreateRequest(BaseModel):
    character_id: str


class WorldBundle(BaseModel):
    world: World
    characters: list[CharacterProfile]
    channels: list[Channel]


class ChannelBundle(BaseModel):
    world: World
    channel: Channel
    characters: list[CharacterProfile]
    seats: list[Seat]
    branches: list[Branch]
    canon_branch_id: str | None
    player_personas: dict[str, str]  # TRPG 玩家人格的受控取值


# ---- 平行线 ----


class BranchCreateRequest(BaseModel):
    from_act_id: str | None = None
    name: str


class BranchUpdateRequest(BaseModel):
    name: str = Field(min_length=1)


# ---- 推演 ----


class RunActRequest(BaseModel):
    direction: str = Field(min_length=1)
    model: str | None = None  # pydantic-ai 模型标识；None 用服务端默认
    rounds: int = Field(default=2, ge=1, le=4)  # 每幕每角色的发言轮数
    narrate: bool = True  # 开场要不要旁白（TRPG 模式总是要）
    director_notes: dict[str, str] = Field(default_factory=dict)  # 角色 id → 驱动席亲笔的私下提示
    auto_direct: bool = True  # 没写提示的角色由导演助手补


class SegmentRequest(BaseModel):
    kind: Literal["public", "private"]
    model: str | None = None
    rounds: int = Field(default=1, ge=1, le=4)
    member_ids: list[str] = Field(default_factory=list)  # private：参与私聊的角色
    location: str = ""  # private：在哪儿（降级摘要只用它和成员名）
    setup: str = ""  # private：驱动席写的场景说明，只有成员看得见
    narration: str = ""  # public：驱动席亲笔旁白，放在这一段开头
    narrate: bool = False  # public：没写旁白时要不要让旁白助手写一段


class NarrationRequest(BaseModel):
    content: str = Field(min_length=1)


class TurnRequest(BaseModel):
    character_id: str
    action: str = ""
    dialogue: str = ""
    attempt: str = ""  # TRPG：要判定的尝试
    ooc: str = ""  # TRPG：桌外发言


class ActView(BaseModel):
    act: Act
    messages: list[Message]  # 这一幕全部 channel 的消息（作者视图）或该角色可见的（角色视图）
    channels: list[Channel]  # 挂在这一幕上的子 channel（角色视图只含它有成员资格的）
    accepted_candidate_ids: list[str] = Field(default_factory=list)
    accepted_termination_ids: list[str] = Field(default_factory=list)
    busy: bool = False  # 正在推演中


class TimelineView(BaseModel):
    branch: Branch
    entries: list[ActView]  # 已定稿的幕，按 lineage 顺序
    draft: ActView | None  # 未定稿的草稿幕
    viewer: str | None = None  # None = 作者视图；否则是角色视图的角色 id


# ---- 设定 ----


class FactCreateRequest(BaseModel):
    statement: str = Field(min_length=1)
    secret: bool = False


class FactUpdateRequest(BaseModel):
    statement: str | None = None
    secret: bool | None = None


class BranchFactsView(BaseModel):
    effective: list[Fact]  # 在这条线上生效的设定（世界层 + 本线 lineage 上出生的 channel 层 + 草稿里收下的）
    elsewhere: list[Fact]  # 只在别的平行线上成立的 channel 层设定，可以带过来（cherry-pick）
    terminated: list[Fact]  # 在这条线上已经不再成立的设定


# ---- 其他 ----


class ModelsResponse(BaseModel):
    default: str
    models: list[ModelInfo]


class CompareRequest(BaseModel):
    other_branch_id: str
    model: str | None = None
