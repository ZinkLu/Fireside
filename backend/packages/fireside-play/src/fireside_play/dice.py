"""Table rolls: dice notation from fireside_dice, with the table's validation errors and roll records."""

import fireside_dice
from fireside_dice import Dice, DiceError, Term
from fireside_kernel.errors import ValidationError

from fireside_models.play import RollComparator, RollOutcome


def parse_formula(formula: str) -> list[Term]:
    try:
        return fireside_dice.parse_formula(formula)
    except DiceError as exc:
        raise ValidationError(str(exc)) from exc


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
    try:
        rolled = fireside_dice.roll(dice, formula, target=target, comparator=comparator)
    except DiceError as exc:
        raise ValidationError(str(exc)) from exc
    return RollOutcome(
        formula=formula,
        value=rolled.value,
        dice=rolled.faces,
        reason=reason,
        target=target,
        comparator=comparator,
        success=rolled.success,
        actor=actor,
        secret=secret,
    )
