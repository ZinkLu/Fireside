# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools==4.68.0", "brotli==1.2.1"]
# ///
"""Run with uv to rebuild the common-character WOFF2 files from the pinned upstream fonts."""

from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

PACKAGE = Path(__file__).resolve().parents[1]
SOURCE = PACKAGE / "node_modules" / "@fontpkg" / "glow-sans-sc"
OUTPUT = PACKAGE / "src" / "assets" / "fonts"


def is_common(codepoint: int) -> bool:
    # The full faces in system.css cover these three ranges. Keep all other
    # upstream glyphs and the GB 2312 Han characters in the common faces.
    unified_ideograph = (
        0x3400 <= codepoint <= 0x4DBF
        or 0x4E00 <= codepoint <= 0x9FFF
        or 0x20000 <= codepoint <= 0x2FFFF
    )
    return not unified_ideograph or bool(chr(codepoint).encode("gb2312", errors="ignore"))


def build(weight: str) -> None:
    with TTFont(SOURCE / f"GlowSansSC-Normal-{weight}.otf", recalcTimestamp=False) as font:
        options = subset.Options()
        options.layout_features = ["*"]
        options.name_IDs = ["*"]
        options.name_languages = ["*"]
        subsetter = subset.Subsetter(options=options)
        subsetter.populate(unicodes=[code for code in font.getBestCmap() if is_common(code)])
        subsetter.subset(font)
        font.flavor = "woff2"
        font.save(OUTPUT / f"glow-sans-sc-common-{weight.lower()}.woff2")


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for weight in ("Regular", "Medium", "Bold"):
        build(weight)
