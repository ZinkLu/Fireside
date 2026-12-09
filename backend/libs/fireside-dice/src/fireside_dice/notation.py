"""Dice notation: dice pools with keep-highest and keep-lowest selectors, constants and target checks.

A formula joins signed terms with + or -: dice such as ``2d6`` or ``d20``, pools that keep their highest or
lowest dice such as ``2d20kh1`` or ``4d6kl3``, and constants. Case and whitespace are ignored. A formula is at
most 80 characters and rolls at most 100 dice in all, each with 2 to 1000 sides.

The whole formula is validated before the first die is rolled. Every die is then rolled in formula order,
including the dice a selector drops, so a scripted ``Dice`` replays a roll exactly.
"""

import operator
import re
import secrets
from collections.abc import Callable
from typing import Literal, NamedTuple, Protocol

#: How a total is compared with its target.
Comparator = Literal[">=", "<=", ">", "<"]


class DiceError(ValueError):
    """The formula or comparator is not valid. No die was rolled."""


class Dice(Protocol):
    """A source of die faces. Inject a scripted source to make rolls deterministic."""

    def roll(self, sides: int) -> int: ...


class SystemDice:
    """Fair dice drawn from the operating system's cryptographically secure random source."""

    def roll(self, sides: int) -> int:
        return secrets.randbelow(sides) + 1


class Term(NamedTuple):
    """One signed term of a formula. A constant has no sides, and its value is both its count and kept."""

    sign: int
    count: int
    sides: int
    #: "h" keeps the highest dice, "l" the lowest, "" all of them.
    keep: str
    kept: int


class Roll(NamedTuple):
    """The total of a formula, every face rolled in order, and whether the total met its target."""

    value: int
    faces: tuple[int, ...]
    #: None when the roll had no target.
    success: bool | None


_TERM = re.compile(r"([+-]?)(?:(\d*)d(\d+)(?:k([hl])(\d+))?|(\d{1,5}))")
_COMPARE: dict[str, Callable[[int, int], bool]] = {
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
}


def parse_formula(formula: str) -> list[Term]:
    """Split a formula into its terms. Raise DiceError if it is not valid notation within the limits."""
    text = "".join(formula.lower().split())
    parts = list(_TERM.finditer(text))
    if len(formula) > 80 or not parts or "d" not in text or "".join(p[0] for p in parts) != text:
        raise DiceError("Supply a dice formula such as 2d6+3 or 2d20kh1.")
    terms: list[Term] = []
    total = 0
    for index, part in enumerate(parts):
        sign, count, sides, keep, number, constant = part.groups()
        if index and not sign:
            raise DiceError("Join dice terms with + or -.")
        n, s = (int(constant), 0) if constant else (int(count or 1), int(sides))
        selected = int(number) if keep else n
        if not constant:
            total += n
            if not (1 <= selected <= n and total <= 100 and 2 <= s <= 1000):
                raise DiceError(
                    "Invalid dice count, die size, or keep count: use at most 100 dice total, 2-1000 sides per die, "
                    "and keep between 1 and the pool's dice count."
                )
        terms.append(Term(-1 if sign == "-" else 1, n, s, keep or "", selected))
    return terms


def roll(dice: Dice, formula: str, *, target: int | None = None, comparator: Comparator = ">=") -> Roll:
    """Roll a formula and compare its total with the target, if there is one.

    The comparator and then the formula are validated first: a DiceError means no die was rolled.
    """
    compare = _COMPARE.get(comparator)
    if compare is None:
        raise DiceError("Unknown roll comparator.")
    value = 0
    faces: list[int] = []
    for sign, count, sides, keep, kept in parse_formula(formula):
        if sides:
            rolls = [dice.roll(sides) for _ in range(count)]
            faces.extend(rolls)
            value += sign * sum(sorted(rolls, reverse=keep == "h")[:kept])
        else:
            value += sign * count
    return Roll(value=value, faces=tuple(faces), success=None if target is None else compare(value, target))
