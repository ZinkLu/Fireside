"""Text normalization used by document identity."""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")


def normalize_name(s: str) -> str:
    """Normalize a document name for comparison."""
    return _WS.sub("", unicodedata.normalize("NFKC", s or "")).casefold()
