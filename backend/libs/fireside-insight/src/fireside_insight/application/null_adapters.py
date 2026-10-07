"""缺省模型端口（09-insight.md §3.1）：未配置模型时不分类、不改写。"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_channel.domain.model import Event
from fireside_kernel.attribution import ModelAttribution

from fireside_insight.domain.ports import OocLabel

logger = logging.getLogger(__name__)


class NullOocClassifier:
    version = "null"

    async def classify(
        self, events: Sequence[Event], *, attribution: ModelAttribution = ModelAttribution()
    ) -> Sequence[OocLabel]:
        logger.debug("null ooc classifier: %d event(s) left unclassified", len(events))
        return []


class NullModalRewriter:
    rewritten = False

    async def to_conditionals(
        self, assertions: Sequence[str], condition: str, *, attribution: ModelAttribution = ModelAttribution()
    ) -> Sequence[str]:
        logger.debug("null modal rewriter: %d assertion(s) returned unchanged", len(assertions))
        return list(assertions)
