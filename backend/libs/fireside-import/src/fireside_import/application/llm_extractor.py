"""``Extractor`` 的模型实现：fireside_llm Gateway，受限输出（pydantic schema）。

purpose：规则书 ``rulebook_extract``；剧本切分与抽取 ``script_import``（02-llm.md 路由表）。
CallContext 带 ``job_id`` 与 ``world_id``（INV-9：账本按导入作业归因）。调用方保证不在写事务内调用。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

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


@dataclass(frozen=True)
class _Msg:  # fireside_llm 尚不可用时的最小替身
    role: str
    content: str


def _llm_types() -> tuple[Any, Any]:
    try:
        from fireside_llm import CallContext, Message  # type: ignore[attr-defined]

        return Message, CallContext
    except ImportError:  # pragma: no cover - 并行开发期
        return _Msg, None


class LlmExtractor:
    def __init__(self, gateway: Any) -> None:
        self.gateway = gateway

    def _call(self, purpose: str, system: str, user: str, schema: type[BaseModel], ctx: ExtractionContext) -> Any:
        msg, ctx_cls = _llm_types()
        call_ctx: Any = (
            ctx_cls(world_id=ctx.world_id, job_id=ctx.job_id)
            if ctx_cls is not None
            else {"world_id": ctx.world_id, "job_id": ctx.job_id}
        )
        logger.info("extract call purpose=%s job=%s chars=%d", purpose, ctx.job_id, len(user))
        out, _usage = self.gateway.call(
            purpose,
            [msg(role="system", content=system), msg(role="user", content=user)],
            ctx=call_ctx,
            output_schema=schema,
        )
        return out if isinstance(out, schema) else schema.model_validate(out)

    def extract_rulebook(self, chunk_text: str, ctx: ExtractionContext) -> RulebookExtraction:
        system = load_prompt("rulebook").format(
            predicates="、".join(ctx.predicates),
            known_entities="、".join(ctx.known_entities) or "（无）",
            section_path=" / ".join(ctx.section_path) or "（无）",
            world_name=ctx.world_name or "（未命名）",
        )
        return self._call(PURPOSE_RULEBOOK, system, chunk_text, RulebookExtraction, ctx)

    def split_scenes(self, text: str, ctx: ExtractionContext | None = None) -> Sequence[SceneSpan]:
        out = self._call(PURPOSE_SCRIPT, load_prompt("script_split"), text, SceneSplit, ctx or ExtractionContext())
        return list(out.scenes)

    def extract_scene(self, scene_text: str, ctx: ExtractionContext) -> SceneExtraction:
        system = load_prompt("script_extract").format(known_entities="、".join(ctx.known_entities) or "（无）")
        return self._call(PURPOSE_SCRIPT, system, scene_text, SceneExtraction, ctx)
