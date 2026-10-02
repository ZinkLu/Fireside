"""可读层文案资源（10-export.md §4.8）。章节名、层标题、舞台提示括号都从这里取，避开术语表 §7 禁用词。"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from fireside_export.templates.zh_cn import STRINGS as ZH_CN

logger = logging.getLogger(__name__)

_LOCALES: dict[str, Mapping[str, str]] = {"zh-CN": ZH_CN}


def strings(locale: str = "zh-CN") -> Mapping[str, str]:
    s = _LOCALES.get(locale)
    if s is None:
        logger.warning("export locale %s has no template; falling back to zh-CN", locale)
        return ZH_CN
    return s
