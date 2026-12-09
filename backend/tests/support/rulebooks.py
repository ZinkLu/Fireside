"""A small rulebook for tests to bind, with or without a core chapter."""

from __future__ import annotations

#: The rule system the rulebook installs as.
SYSTEM = "ember-rules"
#: The attribute keys its document types define, in the rulebook's order; its omen type defines none.
ATTRIBUTE_KEYS = {"character": ["hp", "grit", "wits"], "relic": ["charge", "bound_to"]}
#: Its core rules as the front stage's frozen reference holds them, when its first chapter is marked core.
CORE_RULES = "# Checks\n\nRoll two six-sided dice and add grit or wits; eight or more succeeds."


def rulebook(*, core: bool) -> list[tuple[str, str]]:
    """The rulebook's files: two document types with attributes and one without, and two chapters, the first marked
    core only when `core` is set."""
    marker = "---\nattributes: {core: true}\n---\n" if core else ""
    return [
        (
            "rule.md",
            f"---\nsystem: {SYSTEM}\ntitle: Ember Rules\ndoc_types:\n"
            "  - key: character\n    label: Character\n    properties:\n"
            "      - {key: hp, kind: number}\n      - {key: grit, kind: number}\n      - {key: wits, kind: number}\n"
            "  - {key: omen, label: Omen}\n"
            "  - key: relic\n    label: Relic\n    properties:\n"
            "      - {key: charge, kind: number}\n      - {key: bound_to, kind: text}\n---\n",
        ),
        ("Basics/Checks.md", f"{marker}Roll two six-sided dice and add grit or wits; eight or more succeeds."),
        ("Relics.md", "A relic spends one charge each time it is used."),
    ]


__all__ = ["ATTRIBUTE_KEYS", "CORE_RULES", "SYSTEM", "rulebook"]
