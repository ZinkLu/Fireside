"""``ProseGateway`` 的模型实现：fireside_llm Gateway，purpose 固定 ``render_prose``（INV-9：job_id 进账本归因）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from fireside_export.domain.ports import ProseBlock

logger = logging.getLogger(__name__)

PURPOSE = "render_prose"

SYSTEM_PROMPT = (
    "你是中文文字编辑。只润色措辞，使行文更通顺、更有文学性；"
    "不得增删情节、人物、事实或因果，不得合并或拆分段落，不得改变说话人。"
    "按输入顺序逐条返回，anchor_ids 必须与输入原样一致。"
)


class PolishedBlock(BaseModel):
    anchor_ids: list[str] = Field(default_factory=list)
    text: str


class PolishOutput(BaseModel):
    blocks: list[PolishedBlock] = Field(default_factory=list)


@dataclass(frozen=True)
class _Msg:  # fireside_llm 尚不可用时的最小替身（形状同 fireside_llm.Message）
    role: str
    content: str


def _llm_types() -> tuple[Any, Any]:
    try:
        from fireside_llm import CallContext, Message  # type: ignore[attr-defined]

        return Message, CallContext
    except ImportError:  # pragma: no cover - 并行开发期
        logger.debug("fireside_llm Message/CallContext unavailable; using local stand-ins")
        return _Msg, None


class LlmProseGateway:
    def __init__(self, gateway: Any, *, world_id: str | None = None, channel_id: str | None = None) -> None:
        self.gateway = gateway
        self.world_id = world_id
        self.channel_id = channel_id

    def polish(self, blocks: Sequence[ProseBlock], *, job_id: str) -> Sequence[ProseBlock]:
        message_cls, ctx_cls = _llm_types()
        payload = PolishOutput(blocks=[PolishedBlock(anchor_ids=list(b.anchor_ids), text=b.text) for b in blocks])
        messages = [
            message_cls(role="system", content=SYSTEM_PROMPT),
            message_cls(role="user", content=payload.model_dump_json()),
        ]
        ctx: Any
        if ctx_cls is not None:
            ctx = ctx_cls(world_id=self.world_id, channel_id=self.channel_id, job_id=job_id)
        else:  # pragma: no cover
            ctx = {"job_id": job_id, "world_id": self.world_id, "channel_id": self.channel_id}
        logger.info("render_prose call job=%s blocks=%d", job_id, len(blocks))
        out, _usage = self.gateway.call(PURPOSE, messages, ctx=ctx, output_schema=PolishOutput)
        if not isinstance(out, PolishOutput):
            out = PolishOutput.model_validate(out)
        return [ProseBlock(anchor_ids=tuple(b.anchor_ids), text=b.text) for b in out.blocks]
