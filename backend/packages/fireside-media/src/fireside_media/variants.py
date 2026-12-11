"""WebP renditions of whole images, square avatars, and stage frames.

The specification of every rendition is fixed here and never configured. Renditions are cached on disk and in
browsers under their name forever, so a changed specification must use a new name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fireside_kernel.errors import ValidationError

from fireside_models.media import FaceFocus, ImageView, MediaAsset, StageFrame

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
_PIXEL = r"(0|[1-9][0-9]{0,8})"
_STAGE = re.compile(rf"stage-{_PIXEL}-{_PIXEL}-{_PIXEL}-{_PIXEL}")


@dataclass(frozen=True, kw_only=True)
class VariantSpec:
    """A requested rendition: its name, its longest edge and, for a crop, its source rectangle."""

    name: str
    max_px: int
    box: FaceFocus | StageFrame | None = None


def parse_variant(name: str) -> VariantSpec:
    """Read a fixed size or a coordinate-addressed face or stage crop."""
    if name in FIXED_VARIANTS:
        return VariantSpec(name=name, max_px=FIXED_VARIANTS[name])
    match = _FACE.fullmatch(name)
    if match and int(match[3]) > 0:
        x, y, side = map(int, match.groups())
        return VariantSpec(name=name, max_px=FACE_PX, box=FaceFocus(x=x, y=y, s=side))
    match = _STAGE.fullmatch(name)
    if match and int(match[3]) > 0 and int(match[4]) > 0:
        x, y, width, height = map(int, match.groups())
        return VariantSpec(
            name=name, max_px=FIXED_VARIANTS["wide"], box=StageFrame(x=x, y=y, width=width, height=height)
        )
    raise ValidationError(
        "Unsupported image variant",
        {"variant": name[:40], "allowed": [*FIXED_VARIANTS, "face-{x}-{y}-{s}", "stage-{x}-{y}-{width}-{height}"]},
    )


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


def portrait_frame(width: int, height: int, face: FaceFocus | None) -> StageFrame | None:
    """Extend a supplied face region to the upper body. A generated avatar square is not a face annotation."""
    # A pinpoint detail or a square in the bottom third gives too little evidence for an upper-body crop.
    if face is None or face.s * 12 < min(width, height) or face.y + face.s // 2 > height * 2 // 3:
        return None
    # Leave a quarter of a head above the face and room on both sides for shoulders and props.
    w = min(width, face.s * 5 // 2)
    h = min(height, face.s * 3)
    return StageFrame(
        x=max(0, min(face.x + (face.s - w) // 2, width - w)),
        y=max(0, min(face.y - face.s // 4, height - h)),
        width=w,
        height=h,
    )


def check_stage_frame(frame: StageFrame, width: int | None, height: int | None) -> None:
    if not width or not height or frame.x + frame.width > width or frame.y + frame.height > height:
        raise ValidationError("The stage frame must lie inside the image", {"stage_frame": frame.model_dump()})


def check_focus(box: FaceFocus, width: int | None, height: int | None) -> None:
    """Refuse a face box that does not lie inside the image."""
    if not width or not height:
        raise ValidationError("This media asset has no image dimensions", {"focus": box.model_dump()})
    if box.x + box.s > width or box.y + box.s > height:
        raise ValidationError(
            "The face box must lie inside the image", {"focus": box.model_dump(), "width": width, "height": height}
        )


def image_view_of(
    key: str,
    width: int,
    height: int,
    focus: FaceFocus | None = None,
    stage_frame: StageFrame | None = None,
    *,
    portrait: bool = False,
) -> ImageView:
    return ImageView(
        key=key,
        width=width,
        height=height,
        face=face_variant(focus or default_focus(width, height)),
        stage_frame=stage_frame,
        portrait_frame=portrait_frame(width, height, focus) if portrait else None,
    )


def image_view(asset: MediaAsset) -> ImageView | None:
    """Describe an image asset for payloads; audio and images without dimensions have no view."""
    if asset.kind != "image" or not asset.width or not asset.height:
        return None
    return image_view_of(
        asset.blob_ref, asset.width, asset.height, asset.focus, asset.stage_frame, portrait=asset.role == "portrait"
    )


def allows_variant(view: ImageView, spec: VariantSpec) -> bool:
    if isinstance(spec.box, FaceFocus):
        return spec.name == view.face or spec.box == default_focus(view.width, view.height)
    return spec.box is None or spec.box in (view.stage_frame, view.portrait_frame)


__all__ = [
    "FACE_PX",
    "FIXED_VARIANTS",
    "WEBP_METHOD",
    "WEBP_QUALITY",
    "VariantSpec",
    "allows_variant",
    "check_focus",
    "check_stage_frame",
    "current_focus",
    "default_focus",
    "face_boxes",
    "face_boxes_of",
    "face_variant",
    "image_view",
    "image_view_of",
    "parse_variant",
    "portrait_frame",
]
