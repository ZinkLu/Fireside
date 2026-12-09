"""The skill-check modifier the bundled D&D SRD 5.2.1 rules give a character card, as a test oracle.

Fireside itself derives no modifier: the rules are text the GM reads, so the model turns a card into a formula. The
deterministic tests use this oracle to pin the cases of issue #79, and the live check of #79 judges a real model's
roll requests against the same function. It follows the resolution steps of the bundled rules (`Overview.md`): a
recorded total in `skill_modifiers` already holds the ability modifier and any Proficiency or Expertise and is used
as it stands; otherwise the ability modifier ((score - 10) / 2, rounded down) is added to the Proficiency Bonus where
the character is proficient, twice the bonus for Expertise.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

#: The ability each SRD skill uses.
SKILL_ABILITY: dict[str, str] = {
    "athletics": "str",
    "acrobatics": "dex",
    "sleight_of_hand": "dex",
    "stealth": "dex",
    "arcana": "int",
    "history": "int",
    "investigation": "int",
    "nature": "int",
    "religion": "int",
    "animal_handling": "wis",
    "insight": "wis",
    "medicine": "wis",
    "perception": "wis",
    "survival": "wis",
    "deception": "cha",
    "intimidation": "cha",
    "performance": "cha",
    "persuasion": "cha",
}


def _listed(attributes: Mapping[str, object], key: str) -> set[str]:
    value = attributes.get(key)
    return {str(item) for item in value} if isinstance(value, list | tuple) else set()


def ability_modifier(score: object) -> int:
    if not isinstance(score, int):
        raise TypeError(f"An ability score is a whole number, not {score!r}")
    return (score - 10) // 2


def derived_modifier(attributes: Mapping[str, object], skill: str) -> int:
    """The modifier derived from the card's ability score and training, whatever total it records."""
    modifier = ability_modifier(attributes[SKILL_ABILITY[skill]])
    bonus = attributes.get("proficiency", 0)
    if not isinstance(bonus, int):
        raise TypeError(f"A proficiency bonus is a whole number, not {bonus!r}")
    if skill in _listed(attributes, "expertise"):
        return modifier + 2 * bonus
    if skill in _listed(attributes, "skill_proficiencies"):
        return modifier + bonus
    # An untrained skill gains nothing from the card's proficiency bonus.
    return modifier


def expected_modifier(attributes: Mapping[str, object], skill: str) -> int:
    """The modifier of a check: the recorded total, used once, or else the derived one."""
    recorded = attributes.get("skill_modifiers")
    if isinstance(recorded, Mapping) and skill in recorded:
        total = recorded[skill]
        if not isinstance(total, int):
            raise TypeError(f"A recorded skill total is a whole number, not {total!r}")
        return total
    return derived_modifier(attributes, skill)


def check_formula(attributes: Mapping[str, object], skill: str) -> str:
    """The d20 formula of a plain skill check, with no situational modifier: for example 1d20+2."""
    return f"1d20{expected_modifier(attributes, skill):+d}"


#: Sparse cards modelled on #79's reproductions: abilities, a proficiency bonus and trained skills, no recorded totals.
BAI = {"level": 3, "proficiency": 2, "int": 10, "wis": 12, "skill_proficiencies": ["investigation"]}
LIU = {"level": 3, "proficiency": 2, "int": 8, "wis": 13, "skill_proficiencies": ["perception"]}
#: A card that records its final totals: Perception with Expertise is +5, which proficiency must not raise again.
WEN = {
    "level": 3,
    "proficiency": 2,
    "int": 10,
    "wis": 13,
    "skill_proficiencies": ["perception"],
    "expertise": ["perception"],
    "skill_modifiers": {"perception": 5},
}


@dataclass(frozen=True)
class Case:
    card: str
    skill: str
    formula: str
    why: str


#: The checks #79 asks for, with the formula each must produce absent other stated modifiers.
CASES = (
    Case("Bai", "investigation", "1d20+2", "derived: INT 10 (+0) plus proficiency 2 for a trained skill"),
    Case("Liu", "perception", "1d20+3", "derived: WIS 13 (+1) plus proficiency 2 for a trained skill"),
    Case("Bai", "perception", "1d20+1", "untrained: WIS 12 (+1) and no proficiency, although the card has a bonus"),
    Case("Wen", "perception", "1d20+5", "recorded: the total already holds Expertise and is used once, not +7"),
    Case("Wen", "insight", "1d20+1", "untrained on a card that records other totals: WIS 13 (+1) only"),
)
CARDS: dict[str, dict[str, object]] = {"Bai": BAI, "Liu": LIU, "Wen": WEN}

__all__ = [
    "BAI",
    "CARDS",
    "CASES",
    "LIU",
    "SKILL_ABILITY",
    "WEN",
    "Case",
    "ability_modifier",
    "check_formula",
    "derived_modifier",
    "expected_modifier",
]
