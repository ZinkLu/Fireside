"""报价（18-mediagen.md §4.7）：零成本纯计算，不依赖历史。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fireside_mediagen.options import validate_options
from fireside_mediagen.purposes import MediaPurpose, Unit, as_media_purpose
from fireside_mediagen.routing import MediaRouter
from fireside_mediagen.types import MediaCallContext, MediaQuote, MediaQuoteLine

logger = logging.getLogger(__name__)


class MediaQuoteEstimator:
    def __init__(self, router: MediaRouter) -> None:
        self.router = router

    def quote(
        self,
        purpose: MediaPurpose | str,
        options: Mapping[str, Any],
        count: int,
        ctx: MediaCallContext,
        *,
        characters: int | None = None,
    ) -> MediaQuote:
        p = as_media_purpose(purpose)
        spec = self.router.resolve(p, ctx)
        opts = validate_options(spec, options)
        count = max(1, min(count, spec.max_count))
        duration = float(opts["duration_s"]) if "duration_s" in opts else None
        units = spec.price.units(count, duration, characters)
        est = 0 if spec.free else spec.price.estimate(opts, count, duration, characters)
        if not spec.free and spec.price.unit == Unit.character and characters is None:
            est = None
        line = MediaQuoteLine(
            purpose=p,
            model=spec.id,
            count=count,
            unit=spec.price.unit,
            units=units,
            est_usd_micros=est or 0,
            cost_unknown=est is None,
        )
        logger.info(
            "media quote %s model=%s count=%d units=%d %s est=%s", p, spec.id, count, units, spec.price.unit, est
        )
        return MediaQuote(lines=(line,), total_usd_micros=line.est_usd_micros, cost_unknown=line.cost_unknown)
