"""Golden behavior of table dice: notation, keep selectors, comparators, targets and the order of die rolls.

The expected values were recorded from the implementation before dice notation moved into the fireside-dice
library (#49). A change to any of them changes what GMs, players and AI seats see at the table.
"""

import secrets

import pytest
from fireside_dice import SystemDice
from fireside_kernel.errors import ValidationError

from fireside_play.dice import parse_formula, roll_check
from fireside_models.play import RollOutcome

FORMULA = "Supply a dice formula such as 2d6+3 or 2d20kh1."
JOIN = "Join dice terms with + or -."
LIMITS = (
    "Invalid dice count, die size, or keep count: use at most 100 dice total, 2-1000 sides per die, "
    "and keep between 1 and the pool's dice count."
)
COMPARATOR = "Unknown roll comparator."

#: Accepted formulas and their terms: (sign, dice count or constant, die size or 0 for a constant, keep, dice kept).
PARSED = {
    "1dF": [(1, 1, "F", "", 1)],
    "2d6+3": [(1, 2, 6, "", 2), (1, 3, 0, "", 3)],
    "2d20kh1": [(1, 2, 20, "h", 1)],
    "2d20kl1": [(1, 2, 20, "l", 1)],
    "d20": [(1, 1, 20, "", 1)],
    "1d20": [(1, 1, 20, "", 1)],
    "D20": [(1, 1, 20, "", 1)],
    "2D20 KH1 + 5": [(1, 2, 20, "h", 1), (1, 5, 0, "", 5)],
    " 1 d 2 0 ": [(1, 1, 20, "", 1)],
    "1d6 k h1": [(1, 1, 6, "h", 1)],
    "-1d4": [(-1, 1, 4, "", 1)],
    "+1d6": [(1, 1, 6, "", 1)],
    "1d6-2": [(1, 1, 6, "", 1), (-1, 2, 0, "", 2)],
    "1d8+1d6+2": [(1, 1, 8, "", 1), (1, 1, 6, "", 1), (1, 2, 0, "", 2)],
    "d6 + d6": [(1, 1, 6, "", 1), (1, 1, 6, "", 1)],
    "2d20kh1+1d6-2": [(1, 2, 20, "h", 1), (1, 1, 6, "", 1), (-1, 2, 0, "", 2)],
    "4d6kh3": [(1, 4, 6, "h", 3)],
    "4d6kl3": [(1, 4, 6, "l", 3)],
    "1d6kh1": [(1, 1, 6, "h", 1)],
    "2d6kh2": [(1, 2, 6, "h", 2)],
    "10d10kl10": [(1, 10, 10, "l", 10)],
    "99d2": [(1, 99, 2, "", 99)],
    "100d6": [(1, 100, 6, "", 100)],
    "100d6kh100": [(1, 100, 6, "h", 100)],
    "50d6+50d6": [(1, 50, 6, "", 50), (1, 50, 6, "", 50)],
    "1d2": [(1, 1, 2, "", 1)],
    "1d1000": [(1, 1, 1000, "", 1)],
    "01d6": [(1, 1, 6, "", 1)],
    "1d0020": [(1, 1, 20, "", 1)],
    "1d6kh01": [(1, 1, 6, "h", 1)],
    "3+1d6": [(1, 3, 0, "", 3), (1, 1, 6, "", 1)],
    "-2+1d6": [(-1, 2, 0, "", 2), (1, 1, 6, "", 1)],
    "0+1d6": [(1, 0, 0, "", 0), (1, 1, 6, "", 1)],
    "1d20+0": [(1, 1, 20, "", 1), (1, 0, 0, "", 0)],
    "1d6+99999": [(1, 1, 6, "", 1), (1, 99999, 0, "", 99999)],
    "1d6" + " " * 77: [(1, 1, 6, "", 1)],
}

#: Rejected formulas and the message the caller receives.
REJECTED = {
    "": FORMULA,
    "4": FORMULA,
    "d": FORMULA,
    "+": FORMULA,
    "1d20 >= 1": FORMULA,
    "1d6kh": FORMULA,
    "1d6k1": FORMULA,
    "1d20+": FORMULA,
    "1d20++1": FORMULA,
    "1d20+-1": FORMULA,
    "--1d6": FORMULA,
    "1d6+-": FORMULA,
    "1d20*2": FORMULA,
    "1d20/2": FORMULA,
    "1dG": FORMULA,
    "1d%": FORMULA,
    "1d20!": FORMULA,
    "x" * 81: FORMULA,
    "1d6" + " " * 78: FORMULA,
    "1d6+" + "1" * 77: FORMULA,
    "d20d20": JOIN,
    "1d6 1d6": JOIN,
    "1d6+100000": JOIN,
    "1d6+" + "1" * 76: JOIN,
    "101d6": LIMITS,
    "123d6": LIMITS,
    "1000d6": LIMITS,
    "100d6kh101": LIMITS,
    "2d0": LIMITS,
    "00d6": LIMITS,
    "0d6": LIMITS,
    "1d1": LIMITS,
    "1d1001": LIMITS,
    "1d12345": LIMITS,
    "2d20kh0": LIMITS,
    "2d20kh3": LIMITS,
    "1d6kh123": LIMITS,
    "1d20+2d6kh3": LIMITS,
    "50d6+51d6": LIMITS,
}

#: (formula, scripted faces, target, comparator, value, success, die size of each roll in order)
ROLLS = [
    ("2d20kh1+1d6-2", (2, 18, 4), 20, ">=", 20, True, [20, 20, 6]),
    ("2d20kl1", (2, 12), 5, "<=", 2, True, [20, 20]),
    ("4d6kh3", (1, 6, 3, 5), None, ">=", 14, None, [6, 6, 6, 6]),
    ("4d6kl3", (1, 6, 3, 5), 9, "<", 9, False, [6, 6, 6, 6]),
    ("-1d4+3", (4,), 0, ">", -1, False, [4]),
    ("1d20+5", (15,), 20, ">=", 20, True, [20]),
    ("1d20+5", (14,), 20, ">=", 19, False, [20]),
    ("1d20", (10,), 10, ">", 10, False, [20]),
    ("1d20", (10,), 10, "<", 10, False, [20]),
    ("1d20", (10,), 10, "<=", 10, True, [20]),
    ("3+2d6", (6, 6), 15, ">=", 15, True, [6, 6]),
    ("2d6kh2", (3, 4), None, "<", 7, None, [6, 6]),
    ("d6 + d6 - d6", (1, 2, 3), 0, ">=", 0, True, [6, 6, 6]),
    ("1d6kh1", (5,), -5, ">", 5, True, [6]),
    ("2d6+3", (1, 1), 5, ">=", 5, True, [6, 6]),
    ("1d8+1d6+2", (8, 1), 11, ">=", 11, True, [8, 6]),
]


class ScriptedDice:
    """Return the scripted faces in order and record the die size of every roll."""

    def __init__(self, *faces: int) -> None:
        self.faces = list(faces)
        self.sides: list[int] = []

    def roll(self, sides: int) -> int:
        self.sides.append(sides)
        return self.faces.pop(0)


def _rejection(formula: str) -> str:
    with pytest.raises(ValidationError) as caught:
        parse_formula(formula)
    return caught.value.message


def test_formula_grammar_golden():
    assert {formula: parse_formula(formula) for formula in PARSED} == PARSED
    assert {formula: _rejection(formula) for formula in REJECTED} == REJECTED


def test_rolls_golden():
    for formula, faces, target, comparator, value, success, sides in ROLLS:
        dice = ScriptedDice(*faces)
        outcome = roll_check(dice, "Search", target, formula=formula, comparator=comparator, actor="Mara", secret=True)
        assert outcome == RollOutcome(
            formula=formula,
            value=value,
            reason="Search",
            target=target,
            success=success,
            secret=True,
            actor="Mara",
            dice=faces,
            comparator=comparator,
        ), formula
        assert (dice.sides, dice.faces) == (sides, []), formula


def test_roll_defaults_keep_the_formula_as_written():
    outcome = roll_check(ScriptedDice(7), formula=" 1D20 ")
    assert outcome == RollOutcome(formula=" 1D20 ", value=7, dice=(7,))
    assert (outcome.reason, outcome.target, outcome.success, outcome.secret, outcome.actor, outcome.comparator) == (
        "",
        None,
        None,
        False,
        "",
        ">=",
    )


def test_invalid_rolls_fail_before_any_die_is_rolled():
    cases = [
        ("1d20", "==", COMPARATOR),
        ("1d20", "", COMPARATOR),
        ("not dice", "=>", COMPARATOR),
        ("not dice", ">=", FORMULA),
        ("1d20+2d6kh3", "<=", LIMITS),
        ("1d20 1d6", "<", JOIN),
    ]
    for formula, comparator, message in cases:
        dice = ScriptedDice(1, 2, 3)
        with pytest.raises(ValidationError) as caught:
            roll_check(dice, formula=formula, comparator=comparator)
        assert (caught.value.message, dice.sides) == (message, []), (formula, comparator)


def test_system_dice_draw_from_the_secrets_module(monkeypatch):
    calls: list[int] = []

    def randbelow(bound: int) -> int:
        calls.append(bound)
        return bound - 1

    monkeypatch.setattr(secrets, "randbelow", randbelow)
    assert [SystemDice().roll(sides) for sides in (2, 6, 20, 1000)] == [2, 6, 20, 1000]
    assert calls == [2, 6, 20, 1000]


def test_system_dice_cover_every_face():
    dice = SystemDice()
    assert {dice.roll(6) for _ in range(2000)} == {1, 2, 3, 4, 5, 6}
    assert {dice.roll(2) for _ in range(200)} == {1, 2}
