"""The fixed WebP renditions of images and the face box that the face rendition crops.

The specification of every rendition is fixed here and never configured. Renditions are cached on disk and in
browsers under their name forever, so a changed specification must use a new name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fireside_kernel.errors import ValidationError

from fireside.models.media import FaceFocus, ImageView, MediaAsset

#: WebP encoder settings shared by every rendition.
WEBP_QUALITY = 82
WEBP_METHOD = 4

#: Longest edge of the renditions that keep the whole image.
FIXED_VARIANTS: dict[str, int] = {"thumb": 256, "medium": 1024, "wide": 1600}

#: Longest edge of the face rendition, a square crop of the original.
FACE_PX = 256

# Coordinates are written without leading zeros so that one box has exactly one name.
_NUMBER = r"(0|[1-9][0-9]{0,4})"
_FACE = re.compile(rf"^face-{_NUMBER}-{_NUMBER}-{_NUMBER}$")


@dataclass(frozen=True, kw_only=True)
class VariantSpec:
    """A requested rendition: its name, its longest edge and, for a face, the box it crops."""

    name: str
    max_px: int
    box: FaceFocus | None = None


def parse_variant(name: str) -> VariantSpec:
    """Read a rendition name: thumb, medium, wide or face-{x}-{y}-{s}."""
    if name in FIXED_VARIANTS:
        return VariantSpec(name=name, max_px=FIXED_VARIANTS[name])
    match = _FACE.match(name)
    if match is None or int(match.group(3)) == 0:
        raise ValidationError(
            "Unsupported image variant", {"variant": name[:40], "allowed": [*FIXED_VARIANTS, "face-{x}-{y}-{s}"]}
        )
    x, y, s = (int(value) for value in match.groups())
    return VariantSpec(name=name, max_px=FACE_PX, box=FaceFocus(x=x, y=y, s=s))


def face_variant(box: FaceFocus) -> str:
    return f"face-{box.x}-{box.y}-{box.s}"


def default_focus(width: int, height: int) -> FaceFocus:
    """Top-centred square whose side is half the width, starting at 6% of the height.

    The side is capped by the height, so wide images still get a square inside the picture.
    """
    side = max(1, min(width // 2, height))
    return FaceFocus(x=(width - side) // 2, y=max(0, min(height * 6 // 100, height - side)), s=side)


def current_focus(asset: MediaAsset) -> FaceFocus | None:
    """The face box of an image: the author's box, else the default box; None without known dimensions."""
    if asset.kind != "image" or not asset.width or not asset.height:
        return None
    return asset.focus or default_focus(asset.width, asset.height)


def face_boxes_of(width: int, height: int, focus: FaceFocus | None = None) -> tuple[FaceFocus, ...]:
    """The face boxes an address may request for dimensions and an optional author focus."""
    default = default_focus(width, height)
    return (default,) if focus is None or focus == default else (focus, default)


def face_boxes(asset: MediaAsset) -> tuple[FaceFocus, ...]:
    """The face boxes an address may request for this image: the author's box and the default box."""
    if asset.kind != "image" or not asset.width or not asset.height:
        return ()
    return face_boxes_of(asset.width, asset.height, asset.focus)


def check_focus(box: FaceFocus, width: int | None, height: int | None) -> None:
    """Refuse a face box that does not lie inside the image."""
    if not width or not height:
        raise ValidationError("This media asset has no image dimensions", {"focus": box.model_dump()})
    if box.x + box.s > width or box.y + box.s > height:
        raise ValidationError(
            "The face box must lie inside the image", {"focus": box.model_dump(), "width": width, "height": height}
        )


def image_view_of(key: str, width: int, height: int, focus: FaceFocus | None = None) -> ImageView:
    """Build an ImageView from a content digest, dimensions, and optional author focus."""
    box = focus or default_focus(width, height)
    return ImageView(key=key, width=width, height=height, face=face_variant(box))


def image_view(asset: MediaAsset) -> ImageView | None:
    """Describe an image asset for payloads; audio and images without dimensions have no view."""
    focus = current_focus(asset)
    if focus is None or asset.width is None or asset.height is None:
        return None
    return image_view_of(asset.blob_ref, asset.width, asset.height, focus)


__all__ = [
    "FACE_PX",
    "FIXED_VARIANTS",
    "WEBP_METHOD",
    "WEBP_QUALITY",
    "VariantSpec",
    "check_focus",
    "current_focus",
    "default_focus",
    "face_boxes",
    "face_boxes_of",
    "face_variant",
    "image_view",
    "image_view_of",
    "parse_variant",
]
