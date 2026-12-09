"""Assemble the system instructions of the front-stage GM and the backstage Director from explicit blocks.

Each block is wrapped in its own tag, in a fixed order: the engine kernel (the role's M1 kernel), the game profile,
the frozen reference, the GM persona and the owner's preferences. The game profile and the preferences are optional
and left out when empty. The same parts always give the same text, byte for byte, so a game's prompt prefix stays
cached for as long as its parts stay the same.
"""

from __future__ import annotations

from dataclasses import dataclass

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

    def assemble(self) -> str:
        parts = {name: getattr(self, name).strip() for name in BLOCKS}
        return "\n\n".join(
            f"<{name}>\n{_contained(text)}\n</{name}>" for name, text in parts.items() if text or name not in _OPTIONAL
        )


__all__ = ["BLOCKS", "PromptAssembler"]
