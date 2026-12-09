"""Reading the tagged blocks of assembled instructions, as a test inspects what a model is sent."""

from __future__ import annotations

import json
import re

_BLOCK = re.compile(r"<(?P<name>[a-z_]+)>\n(?P<text>.*?)\n</(?P=name)>", re.DOTALL)


def blocks(instructions: str) -> dict[str, str]:
    """Each block of assembled instructions by name, in the order they were sent."""
    return {match["name"]: match["text"] for match in _BLOCK.finditer(instructions)}


def frozen_reference(instructions: str) -> dict:
    """The frozen reference of assembled GM or Director instructions, decoded."""
    return json.loads(blocks(instructions)["frozen_reference"])


__all__ = ["blocks", "frozen_reference"]
