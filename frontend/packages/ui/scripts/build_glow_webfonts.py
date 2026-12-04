# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools==4.68.0", "brotli==1.2.1"]
# ///
"""Run with uv to rebuild the common-character Glow Sans SC WOFF2 files from the pinned upstream package."""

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


def _strip_single_pos_negative_width(
    subtable: object, hmtx: dict[str, tuple[int, int]]
) -> None:
    fmt = getattr(subtable, "Format", None)
    if fmt == 1:
        xadv = getattr(subtable.Value, "XAdvance", 0) or 0
        if xadv < 0:
            subtable.Coverage.glyphs = [
                glyph for glyph in subtable.Coverage.glyphs if hmtx[glyph][0] + xadv > 0
            ]
        return
    if fmt == 2:
        kept_glyphs: list[str] = []
        kept_values: list[object] = []
        for glyph, value in zip(subtable.Coverage.glyphs, subtable.Value, strict=True):
            xadv = getattr(value, "XAdvance", 0) or 0
            if hmtx[glyph][0] + xadv > 0:
                kept_glyphs.append(glyph)
                kept_values.append(value)
        subtable.Coverage.glyphs = kept_glyphs
        subtable.Value = kept_values
        subtable.ValueCount = len(kept_values)


def strip_negative_width_gpos(font: TTFont) -> None:
    """Remove halt/palt SinglePos entries that shrink a proportional glyph to <= 0 width.

    Upstream Glow Sans SC narrows U+00B7/U+2022/U+2027/U+30FB (and U+2010) to
    proportional widths (~310-438/1000) while retaining Source Han Sans's -500
    xAdvance adjustment in halt/palt, causing negative advance widths and glyph
    collisions whenever halt or palt is enabled.
    """
    if "GPOS" not in font or "hmtx" not in font:
        return
    gpos = font["GPOS"].table
    if not gpos.FeatureList or not gpos.LookupList:
        return
    hmtx = font["hmtx"].metrics
    target_lookups = {
        lidx
        for feat_rec in gpos.FeatureList.FeatureRecord
        if feat_rec.FeatureTag in ("halt", "palt")
        for lidx in feat_rec.Feature.LookupListIndex
    }
    for lidx in target_lookups:
        lookup = gpos.LookupList.Lookup[lidx]
        for sub in lookup.SubTable:
            actual = sub.ExtSubTable if lookup.LookupType == 9 else sub
            if getattr(actual, "LookupType", lookup.LookupType) == 1:
                _strip_single_pos_negative_width(actual, hmtx)


def save_common(font: TTFont, destination: Path) -> None:
    options = subset.Options()
    options.layout_features = ["*"]
    options.name_IDs = ["*"]
    options.name_languages = ["*"]
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(unicodes=[code for code in font.getBestCmap() if is_common(code)])
    subsetter.subset(font)
    font.flavor = "woff2"
    font.save(destination)


def build(weight: str) -> None:
    with TTFont(SOURCE / f"GlowSansSC-Normal-{weight}.otf", recalcTimestamp=False) as font:
        strip_negative_width_gpos(font)
        save_common(font, OUTPUT / f"glow-sans-sc-common-{weight.lower()}.woff2")


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for weight in ("Regular", "Medium", "Bold"):
        build(weight)
