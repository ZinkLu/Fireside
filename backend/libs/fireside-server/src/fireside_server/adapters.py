"""组合层的 LLM 适配器（curation / insight / channel 不 import fireside_llm，模型实现放在这里）。

另含"预计算"包装：模型调用先在只读阶段完成，写事务里只回放结果（CONVENTIONS §3：写事务内不调模型）。
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from typing import Literal

from fireside_channel.domain.model import Event
from fireside_channel.domain.ports import ActionClassifier, ChannelRepository, EventRepository, SubChannelRepository
from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.ports import SemanticVerdict
from fireside_insight import OocLabel
from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.ids import ActId, EventId, FactId, SubChannelId, WorldId
from fireside_llm import CallContext, Gateway, Message
from fireside_world.domain.model import Fact
from fireside_world.domain.ports import FactRepository
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


def _key(items: Sequence[str]) -> str:
    return hashlib.sha256("\x1f".join(items).encode()).hexdigest()


# ------------------------------------------------------------------ 降级摘要分类（channel.ActionClassifier）
class _IndexOut(BaseModel):
    index: int = Field(description="所选项的下标（从 0 开始）")


class LlmActionClassifier:
    """受限输出 = 枚举下标（D-013）：私聊内容没有任何路径进入摘要句。"""

    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    async def classify(
        self, transcript: Sequence[str], choices: Sequence[str], *, attribution: ModelAttribution
    ) -> int | None:
        options = "\n".join(f"{i}. {c}" for i, c in enumerate(choices))
        msgs = [
            Message(role="system", content="从给定选项里挑一个最贴切描述这段对话的，只回答选项下标。"),
            Message(role="user", content="对话：\n" + "\n".join(transcript) + "\n\n选项：\n" + options),
        ]
        try:
            out, _ = await self.gateway.call(
                "classify_action", msgs, ctx=CallContext.from_attribution(attribution), output_schema=_IndexOut
            )
            return out.index
        except Exception:  # noqa: BLE001 - 分类失败由 safe_index 兜底
            logger.warning("action classification failed", exc_info=True)
            return None


class PrecomputedClassifier:
    """写事务内回放：transcript+choices → 下标。未命中返回 None（→ 缺省首项）。"""

    def __init__(self) -> None:
        self.answers: dict[str, int | None] = {}

    def remember(self, transcript: Sequence[str], choices: Sequence[str], idx: int | None) -> None:
        self.answers[_key([*transcript, "||", *choices])] = idx

    async def classify(
        self, transcript: Sequence[str], choices: Sequence[str], *, attribution: ModelAttribution
    ) -> int | None:
        return self.answers.get(_key([*transcript, "||", *choices]))


async def precompute_degraded_summaries(
    sub_channels: SubChannelRepository,
    events: EventRepository,
    channels: ChannelRepository,
    classifier: ActionClassifier | None,
    act_id: ActId | None = None,
    sub_id: SubChannelId | None = None,
    *,
    phrases: Sequence[str],
    cues: Sequence[str],
) -> PrecomputedClassifier:
    """在只读路径上找出将被关闭的私聊（有事件），预先分类动作短语与神态词（写事务里只回放）。"""
    pre = PrecomputedClassifier()
    if classifier is None:
        return pre
    if sub_id:
        subs = [await sub_channels.get(sub_id)]
    elif act_id:
        subs = list(await sub_channels.by_act(act_id, status="open"))
    else:
        return pre
    for s in subs:
        if s is None or s.kind != "private" or s.status != "open":
            continue
        transcript = [e.content.text for e in await events.by_sub_channel(s.id)]
        if not transcript:
            continue
        channel = await channels.get(s.channel_id)
        attribution = ModelAttribution(
            world_id=channel.world_id if channel else None, channel_id=s.channel_id, act_id=s.act_id
        )
        pre.remember(transcript, phrases, await classifier.classify(transcript, list(phrases), attribution=attribution))
        if s.cue_level == "observable_cue":
            pre.remember(transcript, cues, await classifier.classify(transcript, list(cues), attribution=attribution))
    return pre


# ------------------------------------------------------------------ 桌外分类（insight.OocClassifier）
class _OocItem(BaseModel):
    event_id: EventId
    tag: Literal["stuck", "bored", "confused", "meta"]


class _OocOut(BaseModel):
    items: list[_OocItem] = Field(default_factory=list)


class LlmOocClassifier:
    version = "llm-v1"

    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    async def classify(self, events: Sequence[Event], *, attribution: ModelAttribution) -> Sequence[OocLabel]:
        lines = "\n".join(f"[{e.id}] {getattr(e, 'text', None) or e.content.text}" for e in events)
        msgs = [
            Message(
                role="system",
                content="给每条桌外发言打一个标签：stuck（卡住了）、bored（无聊）、confused（没懂）、"
                "meta（在聊规则或游戏本身）。只引用给出的 id。",
            ),
            Message(role="user", content=lines),
        ]
        out, _ = await self.gateway.call(
            "classify_ooc", msgs, ctx=CallContext.from_attribution(attribution), output_schema=_OocOut
        )
        ids = {e.id for e in events}
        return [OocLabel(i.event_id, i.tag) for i in out.items if i.event_id in ids]


# ------------------------------------------------------------------ 折叠改写（insight.ModalRewriter）
class _CondOut(BaseModel):
    sentences: list[str] = Field(default_factory=list)


class LlmModalRewriter:
    rewritten = True

    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    async def to_conditionals(
        self, assertions: Sequence[str], condition: str, *, attribution: ModelAttribution
    ) -> Sequence[str]:
        msgs = [
            Message(
                role="system", content="把每条断言改写成以给定条件开头的条件句（若……则……），一一对应，不增删内容。"
            ),
            Message(role="user", content=f"条件：{condition}\n断言：\n" + "\n".join(assertions)),
        ]
        out, _ = await self.gateway.call(
            "fold_rewrite", msgs, ctx=CallContext.from_attribution(attribution), output_schema=_CondOut
        )
        if len(out.sentences) != len(assertions):
            logger.warning(
                "fold rewrite returned %d sentences for %d assertions; keeping originals",
                len(out.sentences),
                len(assertions),
            )
            return list(assertions)
        return out.sentences


# ---------------------------------------------------------- 语义冲突（curation.SemanticConflictJudge / Retrieval）
class _VerdictOut(BaseModel):
    existing_fact_id: FactId
    reason: str


class _JudgeOut(BaseModel):
    conflicts: list[_VerdictOut] = Field(default_factory=list)


class LlmSemanticJudge:
    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    async def judge(
        self, candidate: FactCandidate, existing: Sequence[Fact], *, attribution: ModelAttribution
    ) -> Sequence[SemanticVerdict]:
        from fireside_curation import SemanticVerdict

        if not existing:
            return []
        lines = "\n".join(f"[{f.id}] {f.statement}" for f in existing)
        msgs = [
            Message(
                role="system",
                content="判断新说法与哪些既有设定相抵（不能同时为真）。只引用给出的 id，说明原因；没有就返回空。",
            ),
            Message(role="user", content=f"新说法：{candidate.statement}\n既有设定：\n{lines}"),
        ]
        out, _ = await self.gateway.call(
            "conflict_semantic", msgs, ctx=CallContext.from_attribution(attribution), output_schema=_JudgeOut
        )
        return [SemanticVerdict(existing_fact_id=v.existing_fact_id, reason=v.reason) for v in out.conflicts]


class LexicalRetrieval:
    """零模型检索：按语句字符重合度排序（嵌入不可用时的回退）。"""

    def __init__(self, facts: FactRepository) -> None:
        self.facts = facts

    async def similar_facts(
        self, world_id: WorldId, text: str, k: int, candidate_fact_ids: Sequence[FactId]
    ) -> Sequence[FactId]:
        facts = await self.facts.by_ids(candidate_fact_ids)
        chars = set(text)
        scored = sorted(facts, key=lambda f: (-len(chars & set(f.statement)), f.id))
        return [f.id for f in scored[:k]]


class PrecomputedJudge:
    """写事务内回放语义判定（按候选语句索引）。"""

    def __init__(self, verdicts: dict[str, list[SemanticVerdict]]) -> None:
        self.verdicts = verdicts

    async def judge(self, candidate: FactCandidate, existing: Sequence[Fact]) -> Sequence[SemanticVerdict]:
        allowed = {f.id for f in existing}
        return [v for v in self.verdicts.get(candidate.statement, []) if v.existing_fact_id in allowed]


class PrecomputedRetrieval:
    def __init__(self, results: dict[str, list[FactId]]) -> None:
        self.results = results

    async def similar_facts(
        self, world_id: WorldId, text: str, k: int, candidate_fact_ids: Sequence[FactId]
    ) -> Sequence[FactId]:
        allowed = set(candidate_fact_ids)
        return [i for i in self.results.get(text, []) if i in allowed][:k]
