import re
import secrets
from collections import Counter
from itertools import product

import pytest
from fireside_dice import DiceError, DieSize, Roll, SystemDice, Term, parse_formula, roll


class ScriptedDice:
    def __init__(self, *faces: int) -> None:
        self.faces = list(faces)
        self.sides: list[DieSize] = []

    def roll(self, sides: DieSize) -> int:
        self.sides.append(sides)
        return self.faces.pop(0)


def _error(formula: str) -> str:
    with pytest.raises(DiceError) as caught:
        parse_formula(formula)
    return str(caught.value)


def test_terms_carry_sign_count_sides_selector_and_kept_dice():
    assert parse_formula("2D20 kh1 - 3 + d6 + 4d6kl3") == [
        Term(sign=1, count=2, sides=20, keep="h", kept=1),
        Term(sign=-1, count=3, sides=0, keep="", kept=3),
        Term(sign=1, count=1, sides=6, keep="", kept=1),
        Term(sign=1, count=4, sides=6, keep="l", kept=3),
    ]


def test_notation_errors_name_the_problem():
    assert issubclass(DiceError, ValueError)
    assert {formula: _error(formula) for formula in ("", "12", "1d20*2", "1d6kh", "x" * 81, "d6d6")} == {
        "": "Supply a dice formula such as 2d6+3 or 2d20kh1.",
        "12": "Supply a dice formula such as 2d6+3 or 2d20kh1.",
        "1d20*2": "Supply a dice formula such as 2d6+3 or 2d20kh1.",
        "1d6kh": "Supply a dice formula such as 2d6+3 or 2d20kh1.",
        "x" * 81: "Supply a dice formula such as 2d6+3 or 2d20kh1.",
        "d6d6": "Join dice terms with + or -.",
    }


def test_limits_cover_dice_count_die_size_and_keep_count():
    assert parse_formula("100d6") == [Term(1, 100, 6, "", 100)]
    assert parse_formula("100d6kh100") == [Term(1, 100, 6, "h", 100)]
    assert parse_formula("100d6kl1") == [Term(1, 100, 6, "l", 1)]
    assert parse_formula("1d2+1d1000+49d6+49d6kl49")[-1] == Term(1, 49, 6, "l", 49)
    assert parse_formula("1d6" + " " * 77) == [Term(1, 1, 6, "", 1)]
    expected = (
        "Invalid dice count, die size, or keep count: use at most 100 dice total, 2-1000 sides per die, "
        "and keep between 1 and the pool's dice count."
    )
    for formula in ("0d6", "101d6", "123d6", "1000d6", "1d1", "1d1001", "2d6kh0", "2d6kl3", "100d6kh101", "50d6+51d6"):
        assert _error(formula) == expected, formula


def test_roll_keeps_the_selected_dice_and_reports_every_face_in_order():
    dice = ScriptedDice(1, 6, 3, 5, 2)
    assert roll(dice, "4d6kh3-1d4+2") == Roll(value=14 - 2 + 2, faces=(1, 6, 3, 5, 2), success=None)
    assert dice.sides == [6, 6, 6, 6, 4]
    assert roll(ScriptedDice(1, 6, 3, 5), "4d6kl3").value == 9


def test_comparators_check_the_total_against_the_target():
    outcomes = {c: roll(ScriptedDice(10), "1d20", target=10, comparator=c).success for c in (">=", "<=", ">", "<")}
    assert outcomes == {">=": True, "<=": True, ">": False, "<": False}
    assert roll(ScriptedDice(10), "1d20", target=11).success is False
    assert roll(ScriptedDice(10), "1d20").success is None


def test_invalid_rolls_roll_no_dice():
    dice = ScriptedDice(1)
    with pytest.raises(DiceError, match=re.escape("Unknown roll comparator.")):
        roll(dice, "not dice", comparator="==")
    with pytest.raises(DiceError, match=re.escape("Supply a dice formula such as 2d6+3 or 2d20kh1.")):
        roll(dice, "not dice")
    assert dice.sides == []


def test_system_dice_are_uniform_draws_from_secrets(monkeypatch):
    dice = SystemDice()
    assert {dice.roll(4) for _ in range(500)} == {1, 2, 3, 4}
    monkeypatch.setattr(secrets, "randbelow", lambda bound: bound - 1)
    assert dice.roll(20) == 20


def test_all_81_fudge_outcomes(monkeypatch):
    totals = Counter()
    for faces in product((-1, 0, 1), repeat=4):
        draws = iter(faces)

        def draw(bound):
            assert bound == 3
            return next(draws) + 1

        monkeypatch.setattr(secrets, "randbelow", draw)
        result = roll(SystemDice(), "4dF")
        assert result == Roll(sum(faces), faces, None)
        totals[result.value] += 1
    assert [totals[i] for i in range(-4, 5)] == [1, 4, 10, 16, 19, 16, 10, 4, 1]


def test_fudge_pools_keep_faces_and_do_not_alias_d3():
    dice = ScriptedDice(-1, 0, 1, 1, 3, 0, -1)
    result = roll(dice, "4DfKH2 + d3 - 2dFkl1 - 2", target=4)
    assert dice.sides == ["F"] * 4 + [3, "F", "F"]
    assert result == Roll(4, (-1, 0, 1, 1, 3, 0, -1), True)
    assert roll(ScriptedDice(-1, 0), "2dF-1").value == -2
    assert roll(ScriptedDice(0), "df").faces == (0,)


@pytest.mark.parametrize("formula", ["0dF", "dFF", "1dF2", "Fd6", "dFkh0", "dFkl2", "dF+dX", "dF+100d6"])
def test_bad_fudge_notation_rolls_nothing(formula):
    dice = ScriptedDice()
    with pytest.raises(DiceError):
        roll(dice, formula)
    assert not dice.sides
