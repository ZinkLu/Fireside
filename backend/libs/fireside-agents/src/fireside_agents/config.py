"""agents 配置段（YAML: ``agents:``）。"""

from __future__ import annotations

from typing import Annotated, get_args

from pydantic import BaseModel, Field, field_validator

from fireside_agents.model import LoopName


class AgentsConfig(BaseModel):
    loop: Annotated[
        LoopName,
        Field(
            description="跑工具循环的 harness（第二公民，可替换）的全局缺省；角色模板里的 loop 可逐角色覆盖。"
            "目前可选：pydantic_ai（内置）、claude_sdk（需 uv sync --extra claude）、codex（需 --extra codex）、"
            "kimi_code（需本机 Kimi Code 2.x）、opencode（需本机 OpenCode 2.x）"
        ),
    ] = "pydantic_ai"

    @field_validator("loop", mode="before")
    @classmethod
    def _known_loop(cls, v: object) -> object:
        """配置文件写了不认识 / 已移除的引擎名（如 antigravity）：启动即拒绝，报错点名这个名字。"""
        if isinstance(v, str) and v not in get_args(LoopName):
            raise ValueError(
                f"未知的运行引擎：{v}（这个名字不在当前版本的可选引擎里，可能已移除；"
                f"目前可选：{'、'.join(get_args(LoopName))}）"
            )
        return v

    keep_messages: bool = Field(
        True, description="调用记录里保存完整的往返消息（harness 自己的转录格式；关掉只留工具调用与输出）"
    )
    keep_thinking: bool = Field(
        True, description="调用记录的消息里保留模型返回的思考片段（仅供作者查看演出过程；不进事件与上下文）"
    )
    trace_retention_days: int = Field(30, ge=1, description="调用记录保留天数（fireside agents prune / db prune）")
    recall_limit: int = Field(6, ge=1, le=30, description="recall 工具每次最多返回几条")
    known_limit: int = Field(8, ge=1, le=30, description="what_i_know_about / search_facts 每次最多返回几条")
    monologue_temperature: float = Field(0.9, ge=0.0, le=2.0, description="内心独白调用的温度（独白要有个性，不求稳）")
    tool_result_preview_chars: int = Field(200, ge=20, description="调用记录里工具结果的摘要长度")
    tool_timeout_s: float = Field(
        300.0, gt=0, description="单次工具调用的宿主侧超时（秒）；超时按基础设施失败处理，本次 run 中止"
    )
