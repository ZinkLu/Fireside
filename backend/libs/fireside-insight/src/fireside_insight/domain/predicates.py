"""谓词分组（09-insight.md §2.3，读 03-domain-model.md §10 受控词表）。"""

from __future__ import annotations

from typing import Final

RELATION: Final[frozenset[str]] = frozenset(
    {"hostile_to", "allied_with", "related_to", "owes", "knows", "wants", "holds"}
)
POSSESSION: Final[frozenset[str]] = frozenset({"owns", "holds"})
SINGLE_VALUED: Final[frozenset[str]] = frozenset({"located_in", "status_is"})
STATUS: Final[str] = "status_is"
