"""示例数据文件的形状（16-cli-and-samples.md §2.2 / §4.6）：首幕脚本、离线回放脚本、地基验证台方向集。

交换文档（``world.exchange.json``）是线上格式，按 30-contracts/03 的 JSON schema 校验，不在这里建模。
本包只依赖 kernel，所以引用别的上下文结构的字段（剧本设置、总结）保持为 JSON 对象，由消费方的模型解释。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


# ---------------------------------------------------------------- first_act.json
class SampleSeat(_Model):
    entity_ref: str
    occupant: Literal["agent", "human", "vacant"] = "agent"


class SampleChannel(_Model):
    title: str
    preset: str = "screenwriter"
    seats: tuple[SampleSeat, ...] = ()
    settings: dict[str, Any] | None = None  # fireside_channel.ChannelSettings 的 JSON 形态（由组合层解释）


class SamplePlaceholder(_Model):
    function: str
    target: str | None = None  # entity_ref


class SampleDirection(_Model):
    text: str
    granularity: str = "intent"
    placeholders: tuple[SamplePlaceholder, ...] = ()
    axis: str | None = None


class SampleScene(_Model):
    time: str | None = None
    setting: str | None = None
    place: str | None = None


class SampleAct(_Model):
    title: str | None = None
    scene: SampleScene | None = None
    direction: SampleDirection
    present: tuple[str, ...] = ()  # entity_ref
    is_key_act: bool = False


class FirstAct(_Model):
    channel: SampleChannel
    act: SampleAct


# ---------------------------------------------------------------- prerecorded_run.json
class TurnOutput(_Model):
    model_config = ConfigDict(frozen=True, extra="forbid")

    speech: str | None = None
    action: str | None = None
    structured: dict[str, Any] | None = None  # 结构化事件（三元组），由回放方解释
    request_sub_channel: dict[str, Any] | None = None
    check_request: dict[str, Any] | None = None


class DirectorInstruction(_Model):
    entity_ref: str
    text: str


class PrerecordedTurn(_Model):
    round: int
    entity_ref: str
    output: TurnOutput


class PrerecordedRun(_Model):
    version: int = 1
    narration: str = ""
    director_instructions: tuple[DirectorInstruction, ...] = ()
    turns: tuple[PrerecordedTurn, ...] = ()
    summary: dict[str, Any] | None = None  # fireside_rehearsal.Summary 的 JSON 形态（由回放方校验）


# ---------------------------------------------------------------- bench_directions.json
class BenchDirection(_Model):
    depth: int
    axis: str
    axis_value: str
    granularity: str = "intent"
    text: str


class BenchForkChoice(_Model):
    axis_value: str
    text: str


class BenchFork(_Model):
    axis: str
    context: str
    choices: tuple[BenchForkChoice, ...]


class BenchDirections(_Model):
    version: int = 1
    directions: tuple[BenchDirection, ...] = ()
    forks: tuple[BenchFork, ...] = ()


__all__ = [
    "BenchDirection",
    "BenchDirections",
    "BenchFork",
    "BenchForkChoice",
    "DirectorInstruction",
    "FirstAct",
    "PrerecordedRun",
    "PrerecordedTurn",
    "SampleAct",
    "SampleChannel",
    "SampleDirection",
    "SamplePlaceholder",
    "SampleScene",
    "SampleSeat",
    "TurnOutput",
]
