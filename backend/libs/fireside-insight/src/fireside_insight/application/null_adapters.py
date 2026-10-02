"""缺省模型端口（09-insight.md §3.1）：未配置模型时不分类、不改写。"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_channel.domain.model import Event

logger = logging.getLogger(__name__)


class NullOocClassifier:
    version = "null"

    def classify(self, events: Sequence[Event]) -> Sequence[tuple[str, str]]:
        logger.debug("null ooc classifier: %d event(s) left unclassified", len(events))
        return []


class NullModalRewriter:
    rewritten = False

    def to_conditionals(self, assertions: Sequence[str], condition: str) -> Sequence[str]:
        logger.debug("null modal rewriter: %d assertion(s) returned unchanged", len(assertions))
        return list(assertions)
