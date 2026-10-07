"""prose_polish：本包唯一的模型介入点（10-export.md §4.6）。只改措辞，不改结构与锚点。

``polish_tree`` 只对 ``layer ∈ {boxed, body}`` 且类型为 Paragraph / Narration 的块调用 ``ProseGateway``；
台词、舞台提示、GM 备注不动。锚点不一致或文本为空的结果被丢弃（保留原文）；网关失败 → 退化保留原文。
会调用模型：必须在任何写事务之外调用（CONVENTIONS §3）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace

from fireside_kernel.ids import ExportId

from fireside_export.domain.ports import ProseBlock, ProseGateway
from fireside_export.domain.tree import Block, Narration, Paragraph, RenderTree, Section

logger = logging.getLogger(__name__)

BATCH = 20
POLISHED_LAYERS = ("boxed", "body")


@dataclass(frozen=True, kw_only=True)
class PolishResult:
    tree: RenderTree
    calls: int
    changed: int
    completed: bool
    note: str | None = None


ProseCandidate = Narration | Paragraph


def _key(b: ProseCandidate) -> tuple[str, ...]:
    return tuple(a.id for a in b.anchors)


def _candidates(sections: Sequence[Section]) -> list[ProseCandidate]:
    out: list[ProseCandidate] = []
    for s in sections:
        if s.layer in POLISHED_LAYERS:
            out.extend(b for b in s.blocks if isinstance(b, Narration | Paragraph) and b.anchors)
        out.extend(_candidates(s.children))
    return out


def _with_text(b: Block, new_text: dict[int, str]) -> Block:
    if isinstance(b, Narration | Paragraph) and id(b) in new_text:
        return replace(b, text=new_text[id(b)])
    return b


def _apply(sections: Sequence[Section], new_text: dict[int, str]) -> tuple[Section, ...]:
    out: list[Section] = []
    for s in sections:
        blocks = tuple(_with_text(b, new_text) for b in s.blocks)
        out.append(replace(s, blocks=blocks, children=_apply(s.children, new_text)))
    return tuple(out)


async def polish_tree(
    tree: RenderTree, gateway: ProseGateway, *, job_id: ExportId, batch_size: int = BATCH
) -> PolishResult:
    cands = _candidates(tree.sections)
    logger.info("prose polish start job=%s candidates=%d", job_id, len(cands))
    new_text: dict[int, str] = {}
    calls = 0
    completed = True
    for i in range(0, len(cands), batch_size):
        batch = cands[i : i + batch_size]
        req = [
            ProseBlock(
                anchor_ids=_key(b),
                text=b.text,
                kind="narration" if isinstance(b, Narration) else "paragraph",
            )
            for b in batch
        ]
        calls += 1
        try:
            res = list(await gateway.polish(req, job_id=job_id))
        except Exception:  # noqa: BLE001 - 模型不可用：保留原文，不让整个导出失败
            logger.warning(
                "prose polish batch failed job=%s batch=%d; keeping original text",
                job_id,
                i // batch_size,
                exc_info=True,
            )
            completed = False
            continue
        for b, p in zip(batch, res, strict=False):
            if tuple(p.anchor_ids) != _key(b) or not (p.text or "").strip():
                logger.info(
                    "prose polish result discarded (anchor mismatch or empty) job=%s anchors=%s", job_id, _key(b)
                )
                continue
            new_text[id(b)] = p.text.strip()
        if len(res) != len(batch):
            logger.info("prose polish returned %d of %d blocks job=%s", len(res), len(batch), job_id)
    out = replace(tree, sections=_apply(tree.sections, new_text))
    note = None if completed else "润色未完成：部分段落保留原文"
    logger.info("prose polish done job=%s calls=%d changed=%d completed=%s", job_id, calls, len(new_text), completed)
    return PolishResult(tree=out, calls=calls, changed=len(new_text), completed=completed, note=note)
