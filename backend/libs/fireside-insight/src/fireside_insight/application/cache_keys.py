"""观测缓存键（09-insight.md §4.9；INV-7）。键含分支 tip 与世界修订号，任何缓存可清空重建。"""

from __future__ import annotations

from collections.abc import Sequence

from fireside_kernel.ids import ActId, ChannelId, EventId
from fireside_kernel.text import sha256_hex

from fireside_insight.config import InsightConfig

ALGO_VERSION = "1"


def settings_hash(config: InsightConfig) -> str:
    return sha256_hex(config.model_dump_json())[:12]


def compare_key(channel_id: ChannelId, tip_a: str, tip_b: str, world_rev: str, config: InsightConfig) -> str:
    # 有序对：(a, b) 与 (b, a) 的结果方向不同，各自缓存
    return f"insight:compare:{channel_id}:{tip_a}:{tip_b}:{world_rev}:{settings_hash(config)}:{ALGO_VERSION}"


def suspension_key(tip_act_id: ActId, world_rev: str, threshold: int) -> str:
    return f"insight:susp:{tip_act_id}:{world_rev}:{threshold}:{ALGO_VERSION}"


def dead_key(tip_act_id: ActId, world_rev: str, threshold: int) -> str:
    return f"insight:dead:{tip_act_id}:{world_rev}:{threshold}:{ALGO_VERSION}"


def ooc_key(event_id: EventId, classifier_version: str) -> str:
    return f"insight:ooc:{event_id}:{classifier_version}"


def fold_key(channel_id: ChannelId, tips: Sequence[str], world_rev: str, config: InsightConfig) -> str:
    return f"insight:fold:{channel_id}:{','.join(sorted(tips))}:{world_rev}:{settings_hash(config)}:{ALGO_VERSION}"
