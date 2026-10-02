"""驱动席手动裁定：不掷骰，直接给出成败（12-adjudication.md §4.5）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from fireside_kernel.errors import ValidationError

from fireside_adjudication.domain.model import Breakdown, CheckRequest, CheckResult
from fireside_adjudication.domain.ports import Rng


class ManualEngine:
    """``breakdown.engine = "manual"``，无 roll / total / margin。不能经引擎解析（需要驱动席给出成败）。"""

    name: ClassVar[str] = "manual"

    @staticmethod
    def result(success: bool, note: str | None = None) -> CheckResult:
        return CheckResult(
            roll=None,
            total=None,
            success=bool(success),
            margin=None,
            breakdown=Breakdown(engine="manual", dice=None, note=note or None),
        )

    def resolve(self, request: CheckRequest, sheet: Mapping[str, Any], rng: Rng) -> CheckResult:
        raise ValidationError("手动裁定需要驱动席直接给出结果")

    def skills(self, sheet: Mapping[str, Any]) -> Sequence[str]:
        return []
