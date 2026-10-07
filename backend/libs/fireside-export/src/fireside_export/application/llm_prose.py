"""``ProseGateway`` 的模型实现：fireside_llm Gateway，purpose 固定 ``render_prose``（INV-9：job_id 进账本归因）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Literal, Protocol

from fireside_kernel.ids import ChannelId, ExportId, WorldId
from fireside_llm import CallContext, Message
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


class PolishCaller(Protocol):
    """``fireside_llm.Gateway.call`` 的子集（受限输出，一次无工具调用）。"""

    async def call(
        self,
        purpose: str,
        messages: Sequence[Message],
        *,
        ctx: CallContext,
        output_schema: type[BaseModel] | None = None,
    ) -> tuple[object, object]: ...


class LlmProseGateway:
    def __init__(
        self, gateway: PolishCaller, *, world_id: WorldId | None = None, channel_id: ChannelId | None = None
    ) -> None:
        self.gateway = gateway
        self.world_id = world_id
        self.channel_id = channel_id

    async def polish(self, blocks: Sequence[ProseBlock], *, job_id: ExportId) -> Sequence[ProseBlock]:
        payload = PolishOutput(blocks=[PolishedBlock(anchor_ids=list(b.anchor_ids), text=b.text) for b in blocks])
        messages = [
            Message(role="system", content=SYSTEM_PROMPT),
            Message(role="user", content=payload.model_dump_json()),
        ]
        ctx = CallContext(world_id=self.world_id, channel_id=self.channel_id, job_id=job_id)
        logger.info("render_prose call job=%s blocks=%d", job_id, len(blocks))
        out, _usage = await self.gateway.call(PURPOSE, messages, ctx=ctx, output_schema=PolishOutput)
        result = out if isinstance(out, PolishOutput) else PolishOutput.model_validate(out)
        kinds: dict[tuple[str, ...], Literal["paragraph", "narration"]] = {b.anchor_ids: b.kind for b in blocks}
        polished = [
            ProseBlock(anchor_ids=tuple(b.anchor_ids), text=b.text, kind=kinds.get(tuple(b.anchor_ids), "paragraph"))
            for b in result.blocks
        ]
        logger.debug("render_prose result job=%s blocks=%d", job_id, len(polished))
        return polished
