# /// script
# requires-python = ">=3.13"
# dependencies = ["pillow==13.0.0", "numpy==2.5.5", "scipy==1.18.1"]
# ///
"""Reproduce the approved portrait cutouts from Git originals and reviewed masks.

Run `uv run assets/spring-pavilion/remove-backgrounds.py --out /tmp/portraits`.
The retained segmentation masks make this deterministic without a model download.
"""

import argparse
import hashlib
import io
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

SOURCE_REVISION = "e41afa7e51e4ac52e426de2536bed49efc13ec97"
# Path inside SOURCE_REVISION.
ASSET_PATH = "backend/src/fireside/samples/play/spring-pavilion/assets"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def cutout(source, mask, corrections, *, open_sketch=False):
    rgb = np.array(source.convert("RGB")).astype(float)
    probability = np.array(mask) / 255.0
    # Ivory paper and pale fabric share colours. Semantic cores protect the fabric.
    paper = np.median(np.concatenate([rgb[:, :15].reshape(-1, 3), rgb[:, -15:].reshape(-1, 3)]), axis=0)
    distance = np.max(np.abs(rgb - paper), axis=2)
    labels, _ = ndi.label(distance < 24)
    areas = np.bincount(labels.ravel())
    votes = np.bincount(labels.ravel(), weights=probability.ravel()) / np.maximum(areas, 1)
    keep_image = Image.new("L", source.size)
    for polygon in corrections.get("keep", []):
        ImageDraw.Draw(keep_image).polygon([tuple(point) for point in polygon], fill=255)
    keep = np.array(keep_image) > 0
    core = ndi.binary_erosion(probability > 0.97, iterations=4)
    if not open_sketch:
        core |= keep
    clear = (votes[labels] < 0.85) & (labels != 0) & ~core
    for x, y in corrections.get("clear_paper", []):
        if labels[y, x]:
            clear |= labels == labels[y, x]
    # Recover source ink (fine hair, frayed hems and accessories) around the model mask.
    body = ndi.binary_fill_holes((probability > 0.5) | keep)
    nearby = ndi.binary_dilation(body, iterations=18)
    alpha = np.where(nearby & ~clear, 1.0, 0.0)
    soft_keep = ndi.gaussian_filter(keep.astype(float), 4) if open_sketch else keep.astype(float)
    alpha = np.maximum(alpha, soft_keep)
    alpha[alpha < 0.01] = 0
    # Remove the source paper's contribution from the two-pixel antialiased edge.
    boundary = ndi.binary_dilation(clear, iterations=2) & ~clear & nearby
    _, indices = ndi.distance_transform_edt(~(distance > 100), return_indices=True)
    foreground = rgb[tuple(indices)]
    difference = paper - foreground
    coverage = np.clip(
        np.sum((paper - rgb) * difference, axis=2) / np.maximum(np.sum(difference * difference, axis=2), 1), 0, 1
    )
    alpha[boundary] = np.maximum(coverage[boundary], soft_keep[boundary])
    corrected = rgb.copy()
    corrected[boundary] = np.clip(
        (rgb[boundary] - (1 - alpha[boundary, None]) * paper) / np.maximum(alpha[boundary, None], 0.001), 0, 255
    )
    rgba = np.dstack([np.rint(corrected).astype("uint8"), np.rint(alpha * 255).astype("uint8")])
    rgba[alpha == 0, :3] = 0
    return Image.fromarray(rgba)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    corrections = json.loads((HERE / "portrait-masks.json").read_text())
    manifest = {}
    for mask_path in sorted((HERE / "masks").glob("*-mask.png")):
        name = mask_path.name.removesuffix("-mask.png")
        source = subprocess.check_output(["git", "show", f"{SOURCE_REVISION}:{ASSET_PATH}/{name}.png"], cwd=ROOT)
        result = cutout(
            Image.open(io.BytesIO(source)), Image.open(mask_path), corrections.get(name, {}), open_sketch=name == "C07-shen-ping"
        )
        target = args.out / f"{name}.png"
        result.save(target)
        manifest[target.name] = {
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "mask_sha256": hashlib.sha256(mask_path.read_bytes()).hexdigest(),
            "output_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        }
    (args.out / "SHA256.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
