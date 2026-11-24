"""Dice notation, including keep-highest and keep-lowest pools."""

import operator
import re
import secrets
from typing import Protocol

from fireside_kernel.errors import ValidationError

from fireside_play.domain.model import RollComparator, RollOutcome


class Dice(Protocol):
    def roll(self, sides: int) -> int: ...


class SystemDice:
    def roll(self, sides: int) -> int:
        return secrets.randbelow(sides) + 1


_TERM = re.compile(r"([+-]?)(?:(\d{0,2})d(\d{1,4})(?:k([hl])(\d{1,2}))?|(\d{1,5}))")
_COMPARE = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt}


def parse_formula(formula: str) -> list[tuple[int, int, int, str, int]]:
    text = "".join(formula.lower().split())
    parts = list(_TERM.finditer(text))
    if len(formula) > 80 or not parts or "d" not in text or "".join(p[0] for p in parts) != text:
        raise ValidationError("Supply a dice formula such as 2d6+3 or 2d20kh1.")
    terms: list[tuple[int, int, int, str, int]] = []
    total = 0
    for index, part in enumerate(parts):
        sign, count, sides, keep, number, constant = part.groups()
        if index and not sign:
            raise ValidationError("Join dice terms with + or -.")
        n, s = (int(constant), 0) if constant else (int(count or 1), int(sides))
        selected = int(number) if keep else n
        if not constant:
            total += n
            if not (1 <= selected <= n and total <= 100 and 2 <= s <= 1000):
                raise ValidationError("Invalid dice count, die size or keep count.")
        terms.append((-1 if sign == "-" else 1, n, s, keep or "", selected))
    return terms


def roll_check(
    dice: Dice,
    reason: str = "",
    target: int | None = None,
    *,
    formula: str,
    comparator: RollComparator = ">=",
    actor: str = "",
    secret: bool = False,
) -> RollOutcome:
    if comparator not in _COMPARE:
        raise ValidationError("Unknown roll comparator.")
    value = 0
    faces: list[int] = []
    for sign, n, sides, keep, selected in parse_formula(formula):
        if sides:
            rolls = [dice.roll(sides) for _ in range(n)]
            faces.extend(rolls)
            value += sign * sum(sorted(rolls, reverse=keep == "h")[:selected])
        else:
            value += sign * n
    return RollOutcome(
        formula=formula,
        value=value,
        dice=tuple(faces),
        reason=reason,
        target=target,
        comparator=comparator,
        success=None if target is None else _COMPARE[comparator](value, target),
        actor=actor,
        secret=secret,
    )
