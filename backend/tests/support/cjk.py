"""Chinese test text spelled by code point, because backend sources hold no Chinese literals."""

from __future__ import annotations


def han(*codes: int) -> str:
    return "".join(map(chr, codes))


#: Two-character terms of a Chinese rulebook and adventure.
PERCEPTION = han(0x5BDF, 0x89C9)
CHECK = han(0x68C0, 0x5B9A)
DISADVANTAGE = han(0x52A3, 0x52BF)
SILVER_NOTE = han(0x94F6, 0x7968)
LONGSWORD = han(0x957F, 0x5251)
BELFRY = han(0x949F, 0x697C)
COUNTER = han(0x67DC, 0x53F0)
#: Where a weather rule applies: heavy snow, out of doors and indoors.
HEAVY_SNOW = han(0x5927, 0x96EA)
OUTDOORS = han(0x5BA4, 0x5916)
INDOORS = han(0x5C4B, 0x91CC)
#: Single characters that join the terms into sentences without spaces.
AT, UNDER, HIDDEN, OF, WHEN, ROLL = (han(code) for code in (0x5728, 0x4E0B, 0x85CF, 0x7684, 0x65F6, 0x9AB0))
#: What a model writes when it translates a reference qualifier, with the full-width colon Chinese text uses.
RULE_LABEL = han(0x89C4, 0x5219)
WORLD_LABEL = han(0x4E16, 0x754C)
WIDE_COLON = chr(0xFF1A)

__all__ = [
    "AT",
    "BELFRY",
    "CHECK",
    "COUNTER",
    "DISADVANTAGE",
    "HEAVY_SNOW",
    "HIDDEN",
    "INDOORS",
    "LONGSWORD",
    "OF",
    "OUTDOORS",
    "PERCEPTION",
    "ROLL",
    "RULE_LABEL",
    "SILVER_NOTE",
    "UNDER",
    "WHEN",
    "WIDE_COLON",
    "WORLD_LABEL",
    "han",
]
