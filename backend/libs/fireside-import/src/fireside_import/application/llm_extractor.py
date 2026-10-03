"""``Extractor`` 的模型实现：fireside_llm Gateway，受限输出（pydantic schema）。

purpose：规则书 ``rulebook_extract``；剧本切分与抽取 ``script_import``（02-llm.md 路由表）。
CallContext 带 ``job_id`` 与 ``world_id``（INV-9：账本按导入作业归因）。调用方保证不在写事务内调用。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol, TypeVar

from fireside_llm import CallContext, Message
from pydantic import BaseModel

from fireside_import.domain.extraction import (
    ExtractionContext,
    RulebookExtraction,
    SceneExtraction,
    SceneSpan,
    SceneSplit,
)
from fireside_import.prompts import load as load_prompt

logger = logging.getLogger(__name__)

PURPOSE_RULEBOOK = "rulebook_extract"
PURPOSE_SCRIPT = "script_import"

M = TypeVar("M", bound=BaseModel)


class ExtractCaller(Protocol):
    """``fireside_llm.Gateway.call`` 的子集（受限输出，一次无工具调用）。"""

    async def call(
        self,
        purpose: str,
        messages: Sequence[Message],
        *,
        ctx: CallContext,
        output_schema: type[BaseModel] | None = None,
    ) -> tuple[object, object]: ...


class LlmExtractor:
    def __init__(self, gateway: ExtractCaller) -> None:
        self.gateway = gateway

    async def _call(self, purpose: str, system: str, user: str, schema: type[M], ctx: ExtractionContext) -> M:
        call_ctx = CallContext(world_id=ctx.world_id, job_id=ctx.job_id)
        logger.info("extract call purpose=%s job=%s chars=%d", purpose, ctx.job_id, len(user))
        out, _usage = await self.gateway.call(
            purpose,
            [Message(role="system", content=system), Message(role="user", content=user)],
            ctx=call_ctx,
            output_schema=schema,
        )
        result = out if isinstance(out, schema) else schema.model_validate(out)
        logger.debug("extract call done purpose=%s job=%s", purpose, ctx.job_id)
        return result

    async def extract_rulebook(self, chunk_text: str, ctx: ExtractionContext) -> RulebookExtraction:
        system = load_prompt(ctx.source_kind).format(
            predicates="、".join(ctx.predicates),
            known_entities="、".join(ctx.known_entities) or "（无）",
            section_path=" / ".join(ctx.section_path) or "（无）",
            world_name=ctx.world_name or "（未命名）",
        )
        return await self._call(PURPOSE_RULEBOOK, system, chunk_text, RulebookExtraction, ctx)

    async def split_scenes(self, text: str, ctx: ExtractionContext | None = None) -> Sequence[SceneSpan]:
        out = await self._call(
            PURPOSE_SCRIPT, load_prompt("script_split"), text, SceneSplit, ctx or ExtractionContext()
        )
        return list(out.scenes)

    async def extract_scene(self, scene_text: str, ctx: ExtractionContext) -> SceneExtraction:
        system = load_prompt("script_extract").format(known_entities="、".join(ctx.known_entities) or "（无）")
        return await self._call(PURPOSE_SCRIPT, system, scene_text, SceneExtraction, ctx)
