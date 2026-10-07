"""缓存键（06-memory.md §2.2，INV-7）：全部含 act_id 或幕区间；序列化为字符串交给 ``CacheStore``。

键中**不含分支**，所以分岔前的段在两条分支间天然共享（AC-MEM-03）。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from fireside_kernel.ids import ActId, EntityId, SubChannelId
from fireside_kernel.text import sha256_hex

from fireside_memory.domain.segment import Segment

SEP = "|"


@dataclass(frozen=True, kw_only=True)
class DistillKey:
    act_id: ActId
    sub_channel_id: SubChannelId | None
    model_id: str
    prompt_version: str
    # 草稿幕：段内事件身份与渲染输入的哈希（事件可变）；
    # 定稿幕：可见子集签名（覆盖 §6"中途加入私聊"的情况；定稿幕内容不变，因此永不失效）
    content_hash: str | None = None

    @staticmethod
    def for_segment(seg: Segment, *, model_id: str, prompt_version: str, act_is_draft: bool) -> DistillKey:
        h = seg.content_hash()
        return DistillKey(
            act_id=seg.act_id,
            sub_channel_id=seg.sub_channel_id,
            model_id=model_id,
            prompt_version=prompt_version,
            content_hash=("d:" if act_is_draft else "c:") + h,
        )

    def to_str(self) -> str:
        parts = ["distill", self.act_id, self.sub_channel_id or "main", self.model_id, self.prompt_version]
        if self.content_hash:
            parts.append(self.content_hash)
        return SEP.join(parts)


@dataclass(frozen=True, kw_only=True)
class MonologueKey:
    distill: DistillKey
    entity_id: EntityId
    model_id: str
    prompt_version: str

    def to_str(self) -> str:
        return SEP.join(["monologue", self.distill.to_str(), self.entity_id, self.model_id, self.prompt_version])


@dataclass(frozen=True, kw_only=True)
class CompactKey:
    """远段压缩：键是**幕区间**而非分支；``content_hash`` 为输入块的哈希（同区间同输入才共享）。"""

    entity_id: EntityId
    first_act_id: ActId
    last_act_id: ActId
    model_id: str
    prompt_version: str
    content_hash: str

    @staticmethod
    def for_texts(
        entity_id: EntityId,
        first_act_id: ActId,
        last_act_id: ActId,
        texts: Sequence[str],
        *,
        model_id: str,
        prompt_version: str,
    ) -> CompactKey:
        return CompactKey(
            entity_id=entity_id,
            first_act_id=first_act_id,
            last_act_id=last_act_id,
            model_id=model_id,
            prompt_version=prompt_version,
            content_hash=sha256_hex("\x1e".join(texts))[:32],
        )

    def to_str(self) -> str:
        return SEP.join(
            [
                "compact",
                self.entity_id,
                self.first_act_id,
                self.last_act_id,
                self.model_id,
                self.prompt_version,
                self.content_hash,
            ]
        )


@dataclass(frozen=True, kw_only=True)
class EmbedKey:
    text_hash: str
    embed_model_id: str

    @staticmethod
    def for_text(text: str, embed_model_id: str) -> EmbedKey:
        return EmbedKey(text_hash=sha256_hex(text), embed_model_id=embed_model_id)

    def to_str(self) -> str:
        return SEP.join(["embed", self.text_hash, self.embed_model_id])
