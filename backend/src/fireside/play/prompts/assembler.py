"""Assemble the system instructions of the front-stage GM and the backstage Director from explicit blocks.

Each block is wrapped in its own tag, in a fixed order: the engine kernel (the role's M1 kernel), the game profile,
the frozen reference, the GM persona and the owner's preferences. The game profile and the preferences are optional
and left out when empty. The same parts always give the same text, byte for byte, so a game's prompt prefix stays
cached for as long as its parts stay the same.

The front stage's kernel is adapted to the rules its game binds without a model call: its rule mode, which follows
from the game's frozen rule snapshot alone, closes the kernel with how that game adjudicates. A rulebook whose core
chapters the frozen reference holds is ruled from them; a rulebook that marks no core chapter is browsed before an
unfamiliar ruling, with the attribute keys of its document types in the frozen reference; a game without a rulebook
plays by the fiction. The game profile stays an empty slot: nothing compiles one.
"""

from __future__ import annotations

from dataclasses import dataclass

from fireside.models.rule import RuleSnapshot
from fireside.play.prompts import RULE_MODES, RuleMode

#: The blocks in the order they are assembled. The kernel tells the model which of them prevails in a conflict.
BLOCKS = ("engine_kernel", "game_profile", "frozen_reference", "gm_persona", "user_preferences")
#: Blocks that are left out when empty; every other block is always present.
_OPTIONAL = frozenset({"game_profile", "user_preferences"})


def _contained(text: str) -> str:
    """A block's text with every closing tag of a block escaped, so that no text can end a block early.

    The escape is JSON's own for a slash, so a JSON block still decodes to the same value.
    """
    for name in BLOCKS:
        text = text.replace(f"</{name}>", f"<\\/{name}>")
    return text


def rule_mode(rules: RuleSnapshot | None) -> RuleMode:
    """How the front stage of a game that binds these rules adjudicates: from their core chapters, by browsing them
    when they mark none as core, or from the fiction when the game binds no rules."""
    if rules is None:
        return "freeform"
    return "core" if any(doc.core for doc in rules.documents) else "browse"


def rule_attribute_keys(rules: RuleSnapshot) -> dict[str, list[str]]:
    """The attribute keys each document type of the rules defines, in the rules' own order: the statistics a game's
    documents can have. A type that defines none is left out."""
    return {item.key: [prop.key for prop in item.properties] for item in rules.doc_types if item.properties}


@dataclass(frozen=True, slots=True)
class PromptAssembler:
    """The parts of one role's system instructions, assembled into tagged blocks in a fixed order."""

    #: The role's kernel: the shared GM kernel followed by the front-stage or the Director part.
    engine_kernel: str
    #: The game's frozen reference, which never changes during play.
    frozen_reference: str
    #: The GM persona the front stage and the Director share.
    gm_persona: str
    #: How the kernel applies to this game; an empty slot for now.
    game_profile: str = ""
    #: The owner's own instructions for the role, the weakest block.
    user_preferences: str = ""
    #: The front stage's rule mode, whose adjudication closes its engine kernel. The Director adjudicates nothing, so
    #: its kernel has none.
    rule_mode: RuleMode | None = None

    def assemble(self) -> str:
        parts = {name: getattr(self, name).strip() for name in BLOCKS}
        if self.rule_mode is not None:
            parts["engine_kernel"] = "\n\n".join(filter(None, (parts["engine_kernel"], RULE_MODES[self.rule_mode])))
        return "\n\n".join(
            f"<{name}>\n{_contained(text)}\n</{name}>" for name, text in parts.items() if text or name not in _OPTIONAL
        )


__all__ = ["BLOCKS", "PromptAssembler", "rule_attribute_keys", "rule_mode"]
