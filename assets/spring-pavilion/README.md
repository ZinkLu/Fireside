# Spring Pavilion transparent portraits

The nine packaged `C01`–`C09` PNGs in
`backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/` are background-removal
edits of the approved 1086 × 1448 originals. Faces, poses, accessories, colour,
canvas size and existing face-focus coordinates are preserved. No artwork was
regenerated. Location artwork is unchanged.

## Sources

The originals are recoverable from Git revision
`e41afa7e51e4ac52e426de2536bed49efc13ec97` under `backend/src/fireside/samples/play/spring-pavilion/assets/`.
[PR #98](https://github.com/ZinkLu/Fireside/pull/98) records their source archive,
owner approval and original hashes: `firebuddy-spring-pavilion-art-inputs-20261204.zip`
(SHA-256 `cb4f02d84c3a8e9dc1a40f2671133d0b2efaa2d9846f5012991bcc01baad8455`),
following `A-style-cast/current-cast.json`, including the approved seated C07 and
box-carrying C09 overrides. `SHA256.json` records each original, segmentation mask
and finished PNG hash.

## Method and reproduction

Local CPU segmentation used rembg 2.0.89 / ONNX Runtime 1.32.0 with
[IS-Net anime](https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-anime.onnx)
(SHA-256 `f15622d853e8260172812b657053460e20806f04b9e05147d49af7bed31a6e99`).
Masks were obtained with `remove(image, session=new_session("isnet-anime"), only_mask=True)`;
the exact masks are retained here, so reproduction requires no inference or model download.

`remove-backgrounds.py` combines those masks with paper-colour connected regions,
protects pale garment interiors, recovers fine source ink, and removes the ivory
paper contribution from the two-pixel antialiased edge. `portrait-masks.json`
records inspected hair-pocket removals and garment protection corrections. C07's
open sketch edges use a four-pixel feather instead of a hard cut. Opaque interiors
retain the original RGB; only edge matting changes colour. Transparent pixels
have zero RGB. The retained ground ink, loose hairs, props and seated cushions
belong to the approved drawings.

From the repository root:

```sh
uv run assets/spring-pavilion/remove-backgrounds.py --out /tmp/spring-pavilion-cutouts
```

The script pins Pillow 13.0.0, NumPy 2.5.5 and SciPy 1.18.1. Compare its `SHA256.json`
with this directory's manifest before replacing the packaged PNGs. Masks and this
provenance stay outside the sample asset manifest and are not runtime assets.

## Verification

All nine results were inspected individually at full 1086 × 1448 resolution
against dark and light/checker backgrounds, including hair, garment hems,
weapons, C06's medicine box, C07's cushions and C09's box. The source's soft,
unfinished outer cloth strokes on C07 remain soft; they are not redrawn.

`backend/tests/test_spring_pavilion_artwork.py` checks alpha in installed originals,
all three fixed WebP sizes and both permitted face crops, alongside native ZIP
round-trip, references, viewer isolation and factory upgrade coverage. The normal
RGBA derivative pipeline already preserves alpha and needs no change.
Sample version 9 upgrades factory installs; existing games retain their frozen
version and original opaque portraits.
