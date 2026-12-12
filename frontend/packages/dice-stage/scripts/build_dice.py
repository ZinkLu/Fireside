# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=2,<3", "pillow>=11,<13"]
# ///
"""Rebuild the Fireside glTF and its UV atlases with uv run build_dice.py [bold-serif.ttf]."""

import json
import math
import struct
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parents[1] / "src/assets/dice"
GRID, TILE, ATLAS = 9, 112, 1024
FONT = sys.argv[1] if len(sys.argv) > 1 else "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
NOISE = np.random.default_rng(71).random((32, 32, 32))


def unit(v):
    return v / np.linalg.norm(v)


def noise(p):
    """Smooth 3D value noise, sampled in object space across UV seams."""
    i = np.floor(p).astype(int)
    f = p - i
    f = f * f * (3 - 2 * f)
    result = np.zeros(p.shape[:-1])
    for a, b, c in np.ndindex(2, 2, 2):
        index = (i + [a, b, c]) % len(NOISE)
        weight = np.where([a, b, c], f, 1 - f).prod(axis=-1)
        result += weight * NOISE[tuple(index.transpose(2, 0, 1))]
    return result


def opposite_numbering(vertices, faces):
    """Assign 1..N across centrally symmetric faces so opposite faces sum to N+1."""
    sides = len(faces)
    verts = np.array(vertices, dtype=float)
    centers = np.array([verts[f].mean(axis=0) for f in faces])
    numbers = [0] * sides
    half = sides // 2
    evens = iter([sides - 2 * k for k in range(half)] if sides >= 12 else list(range(1, half + 1)))
    if sides == 20:
        evens = iter([20, 2, 14, 8, 16, 6, 18, 4, 12, 10])
    elif sides == 12:
        evens = iter([12, 2, 10, 4, 8, 6])
    elif sides == 8:
        evens = iter([8, 2, 6, 4])
    for i, center in enumerate(centers):
        if not numbers[i]:
            val = next(evens)
            numbers[i] = val
            numbers[int(np.argmin(centers @ center))] = (sides + 1) - val
    return numbers


def solids():
    # D4 — Regular tetrahedron
    tetra = [
        (1, 1, 1),
        (1, -1, -1),
        (-1, 1, -1),
        (-1, -1, 1),
    ]
    tetra_faces = [
        [0, 1, 2],
        [0, 3, 1],
        [0, 2, 3],
        [1, 3, 2],
    ]
    yield "D4", tetra, tetra_faces, [1, 2, 3, 4], [str(n) for n in range(1, 5)]

    # D6 — Cube
    cube = [
        (-1, -1, -1),
        (1, -1, -1),
        (1, 1, -1),
        (-1, 1, -1),
        (-1, -1, 1),
        (1, -1, 1),
        (1, 1, 1),
        (-1, 1, 1),
    ]
    cube_faces = [
        [4, 5, 6, 7],
        [1, 2, 6, 5],
        [3, 7, 6, 2],
        [0, 1, 5, 4],
        [0, 4, 7, 3],
        [0, 3, 2, 1],
    ]
    yield "D6", cube, cube_faces, [1, 3, 2, 5, 4, 6], [str(n) for n in range(1, 7)]

    # D8 — Regular octahedron
    octa = [
        (1, 0, 0),
        (-1, 0, 0),
        (0, 1, 0),
        (0, -1, 0),
        (0, 0, 1),
        (0, 0, -1),
    ]
    octa_faces = [
        [2, 4, 0],
        [2, 0, 5],
        [2, 5, 1],
        [2, 1, 4],
        [3, 0, 4],
        [3, 5, 0],
        [3, 1, 5],
        [3, 4, 1],
    ]
    yield "D8", octa, octa_faces, opposite_numbering(octa, octa_faces), [str(n) for n in range(1, 9)]

    # D10 / D10T (00..90) / D10U (0..9) — Pentagonal trapezohedron
    h = 1.28
    rise = h * math.tan(math.pi / 10) ** 2
    ring = [
        (math.sin(i * math.pi / 5), (-1) ** i * rise, math.cos(i * math.pi / 5))
        for i in range(10)
    ]
    kites = [[10 + i % 2, i, (i + 1) % 10, (i + 2) % 10] for i in range(10)]
    d10_verts = [*ring, (0, h, 0), (0, -h, 0)]
    d10_order = [10, 7, 2, 5, 8, 1, 4, 9, 6, 3]
    yield "D10", d10_verts, kites, d10_order, [str(n) for n in range(1, 11)]
    yield "D10T", d10_verts, kites, d10_order, [f"{n * 10:02d}" for n in range(10)]
    yield "D10U", d10_verts, kites, d10_order, [str(n) for n in range(10)]

    # D20 — Regular icosahedron (constructed before D12 so D12 is its exact geometric dual)
    g = (1 + math.sqrt(5)) / 2
    ico = [
        (-1, g, 0),
        (1, g, 0),
        (-1, -g, 0),
        (1, -g, 0),
        (0, -1, g),
        (0, 1, g),
        (0, -1, -g),
        (0, 1, -g),
        (g, 0, -1),
        (g, 0, 1),
        (-g, 0, -1),
        (-g, 0, 1),
    ]
    triangles = [
        [0, 11, 5],
        [0, 5, 1],
        [0, 1, 7],
        [0, 7, 10],
        [0, 10, 11],
        [1, 5, 9],
        [5, 11, 4],
        [11, 10, 2],
        [10, 7, 6],
        [7, 1, 8],
        [3, 9, 4],
        [3, 4, 2],
        [3, 2, 6],
        [3, 6, 8],
        [3, 8, 9],
        [4, 9, 5],
        [2, 4, 11],
        [6, 2, 10],
        [8, 6, 7],
        [9, 8, 1],
    ]

    # D12 — Regular dodecahedron (exact dual of the icosahedron)
    ico_arr = np.array(ico, dtype=float)
    d12_verts = [tuple(ico_arr[tri].mean(axis=0).tolist()) for tri in triangles]
    d12_arr = np.array(d12_verts, dtype=float)
    d12_faces = []
    for v_idx, v_pos in enumerate(ico_arr):
        axis = unit(v_pos)
        adj = [f_idx for f_idx, tri in enumerate(triangles) if v_idx in tri]
        center = d12_arr[adj].mean(axis=0)
        u = unit(d12_arr[adj[0]] - center)
        w = np.cross(axis, u)
        ring_ids = sorted(adj, key=lambda idx: math.atan2((d12_arr[idx] - center) @ w, (d12_arr[idx] - center) @ u))
        d12_faces.append(ring_ids)
    yield "D12", d12_verts, d12_faces, opposite_numbering(d12_verts, d12_faces), [str(n) for n in range(1, 13)]

    yield "D20", ico, triangles, opposite_numbering(ico, triangles), [str(n) for n in range(1, 21)]


def relief_masks(points, origin, name, sides, label):
    # Supersample the foil, alignment marks and recessed numerals.
    scale = 3
    ratio = TILE / 168.0
    masks = [Image.new("L", (TILE * scale, TILE * scale)) for _ in range(2)]
    gold, ivory = map(ImageDraw.Draw, masks)
    points, origin = points * scale, origin * scale
    border = origin + (points - origin) * 0.89
    gold.line([*map(tuple, border), tuple(border[0])], fill=220, width=max(2, round(3 * ratio)), joint="curve")
    for corner in border:
        axis = unit(origin - corner)
        across = np.array([-axis[1], axis[0]])
        tip = corner + axis * (6 * ratio)
        diamond = [
            tip,
            tip + axis * (7 * ratio) + across * (3 * ratio),
            tip + axis * (16 * ratio),
            tip + axis * (7 * ratio) - across * (3 * ratio),
        ]
        gold.polygon(list(map(tuple, diamond)), fill=235)

    font = ImageFont.truetype(FONT, size=250)
    l, t, r, b = font.getbbox(label)
    max_width = np.ptp(points[:, 0]) * (0.59 if sides == 10 else 0.54)
    max_height = np.ptp(points[:, 1]) * {
        4: 0.35,
        6: 0.49,
        8: 0.36,
        10: 0.28,
        12: 0.43,
        20: 0.37,
    }[sides]
    font = font.font_variant(
        size=max(12, round(250 * min(max_width / max(1, r - l), max_height / max(1, b - t))))
    )
    l, t, r, b = font.getbbox(label)
    x, y = origin
    ivory.text((x - (l + r) / 2, y - (t + b) / 2), label, fill=255, font=font)
    if label in ("6", "9") and name not in ("D4", "D6", "D8"):
        y += (b - t) / 2 + round(7 * ratio)
        bar = max(4, round(8 * ratio))
        ivory.line([(x - bar, y), (x + bar, y)], fill=245, width=max(2, round(4 * ratio)))
    return [mask.resize((TILE, TILE), Image.Resampling.LANCZOS) for mask in masks]


def paint_tile(points, center, right, up, name, sides, slot_idx, label):
    xy = np.column_stack(((points - center) @ right, (points - center) @ -up))
    zoom = (TILE - 10) / np.ptp(xy, axis=0).max()
    origin = (TILE - 1) / 2 - (xy.max(axis=0) + xy.min(axis=0)) / 2 * zoom
    uv = xy * zoom + origin
    iy, ix = np.mgrid[:TILE, :TILE]
    p = (
        center
        + (ix - origin[0])[..., None] / zoom * right
        - (iy - origin[1])[..., None] / zoom * up
    )
    cloud = noise(p * 3.5) + 0.28 * noise(p * 14)
    strata = p @ [2.1, 3.8, -1.5] + 6 * cloud + 0.28 * noise(p * 24)
    veins = np.exp(-8 * np.abs(np.sin(strata * 2.2)))
    grain = np.random.default_rng(sides * 101 + slot_idx + len(name) * 17).normal(0, 1.4, ix.shape)
    stone = 27 + 54 * cloud + 15 * veins + grain
    base = stone[..., None] * [0.84, 0.95, 1.12] + veins[..., None] * [49, 28, 8]
    gold, ivory = relief_masks(uv, origin, name, sides, label)
    g, n = np.asarray(gold) / 255, np.asarray(ivory) / 255
    mask = Image.fromarray(np.maximum(np.asarray(gold), np.asarray(ivory)))
    lip = (
        np.asarray(
            mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(0.55))
        )
        / 255
    )
    base *= 1 - 0.53 * lip[..., None]
    base = base * (1 - g[..., None]) + [219, 167, 102] * g[..., None]
    base = base * (1 - n[..., None]) + [255, 243, 214] * n[..., None]
    relief = np.asarray(mask.filter(ImageFilter.GaussianBlur(0.72)), dtype=float) / 255
    dy, dx = np.gradient(-1.65 * relief)
    normals = np.dstack((-dx, -dy, np.ones_like(dx)))
    normals /= np.linalg.norm(normals, axis=2, keepdims=True)
    maps = [
        base,
        np.dstack(
            (
                255 - 48 * (lip - relief),
                110 + np.round(3 * cloud) * 4 - 34 * g + 16 * n,
                26 + 157 * g + 12 * n,
            )
        ),
        (normals + 1) * 127.5,
    ]
    # Keep a gutter of matching material around each UV island for mipmapping.
    island = Image.new("L", (TILE, TILE))
    ImageDraw.Draw(island).polygon(list(map(tuple, uv)), fill=255)
    island = island.filter(ImageFilter.MaxFilter(9))
    return (
        uv,
        island,
        [Image.fromarray(np.uint8(np.clip(layer, 0, 255).round())) for layer in maps],
    )


def polygon(attributes, points, uv=None, tangent=None):
    normal = unit(np.cross(points[1] - points[0], points[2] - points[0]))
    order = list(range(len(points)))
    if normal @ points[0] < 0:
        normal = -normal
        order.reverse()
    for j in range(1, len(points) - 1):
        for i in (order[0], order[j], order[j + 1]):
            attributes["POSITION"].append(points[i])
            attributes["NORMAL"].append(normal)
            if uv is not None:
                attributes["TEXCOORD_0"].append(uv[i])
                attributes["TANGENT"].append([*tangent, -1])


def model(name, vertices, faces, numbers, labels, atlases, offset):
    sides = len(faces)
    vertices = np.array(vertices, dtype=float)
    vertices /= np.linalg.norm(vertices, axis=1).max()
    shell, rim = defaultdict(list), defaultdict(list)
    corners, edges = defaultdict(list), defaultdict(list)
    frames = [None] * sides
    inset_factor = {4: 0.94, 6: 0.944, 8: 0.948, 10: 0.953, 12: 0.946, 20: 0.95}[sides]

    for ids, slot_one_based in zip(faces, numbers, strict=True):
        slot_idx = slot_one_based - 1
        label = labels[slot_idx]
        face = vertices[ids]
        center = face.mean(axis=0)
        normal = unit(np.cross(face[1] - face[0], face[2] - face[0]))
        if normal @ center < 0:
            normal = -normal
        up = unit(face[0] - center) if sides != 6 else unit(face[2] - face[1])
        right = unit(np.cross(up, normal))
        up = np.cross(normal, right)
        frames[slot_idx] = {
            "normal": normal.round(7).tolist(),
            "up": up.round(7).tolist(),
        }
        inset = center + (face - center) * inset_factor
        uv, island, layers = paint_tile(inset, center, right, up, name, sides, slot_idx, label)
        cell = offset + slot_idx
        tile = (cell % GRID * TILE, cell // GRID * TILE)
        for atlas, layer in zip(atlases, layers, strict=True):
            atlas.paste(layer, tile, island)
        polygon(shell, inset, (uv + 0.5 + tile) / ATLAS, right)
        for i, a in enumerate(ids):
            b = ids[(i + 1) % len(ids)]
            pair = [inset[i], inset[(i + 1) % len(ids)]]
            edges[tuple(sorted((a, b)))].append(pair if a < b else pair[::-1])
            corners[a].append(inset[i])
    for (a, b), (c, d) in edges.values():
        polygon(rim, np.array([a, b, d, c]))
    for i, cap in corners.items():
        axis = unit(vertices[i])
        center = np.mean(cap, axis=0)
        u = unit(cap[0] - center)
        v = np.cross(axis, u)
        ring = sorted(cap, key=lambda p: math.atan2((p - center) @ v, (p - center) @ u))
        polygon(rim, np.array(ring))
    return [shell, rim], frames


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    atlases = [
        Image.new("RGB", (ATLAS, ATLAS), color)
        for color in [(63, 55, 51), (255, 125, 28), (128, 128, 255)]
    ]
    blob = bytearray()
    views, accessors, meshes, nodes = [], [], [], []
    offset = 0
    all_solids = list(solids())
    for idx, (name, vertices, faces, values, labels) in enumerate(all_solids):
        parts, frames = model(name, vertices, faces, values, labels, atlases, offset)
        offset += len(faces)
        primitives = []
        for material, part in enumerate(parts):
            attributes = {}
            for key, data in part.items():
                array = np.asarray(data, dtype="<f4")
                view = {
                    "buffer": 0,
                    "byteOffset": len(blob),
                    "byteLength": array.nbytes,
                    "target": 34962,
                }
                descriptor = {
                    "bufferView": len(views),
                    "componentType": 5126,
                    "type": f"VEC{array.shape[1]}",
                    "count": len(array),
                }
                if key == "POSITION":
                    descriptor.update(
                        min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist()
                    )
                attributes[key] = len(accessors)
                views.append(view)
                accessors.append(descriptor)
                blob.extend(array.tobytes())
            primitives.append({"attributes": attributes, "material": material})
        meshes.append({"name": name, "primitives": primitives})
        nodes.append(
            {
                "name": name,
                "mesh": idx,
                "translation": [(idx - (len(all_solids) - 1) / 2) * 2.2, 0, 0],
                "extras": {"faces": frames},
            }
        )
    images = ["enamel.jpg", "metallic-roughness.png", "engraving-normal.png"]
    embedded = []
    for atlas, filename in zip(atlases, images, strict=True):
        jpeg = filename.endswith(".jpg")
        atlas.save(OUT / filename, optimize=True, **({"quality": 90} if jpeg else {}))
        data = (OUT / filename).read_bytes()
        embedded.append(
            {
                "name": filename,
                "bufferView": len(views),
                "mimeType": "image/jpeg" if jpeg else "image/png",
            }
        )
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob.extend(data)
        blob.extend(bytes(-len(blob) % 4))
    gltf = {
        "asset": {"version": "2.0", "generator": "Fireside · build_dice.py"},
        "scene": 0,
        "scenes": [{"name": "Fireside Dice", "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": [
            {
                "name": "Engraved enamel",
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "metallicRoughnessTexture": {"index": 1},
                },
                "occlusionTexture": {"index": 1},
                "normalTexture": {"index": 2, "scale": 0.8},
            },
            {
                "name": "Brushed brass",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.64, 0.39, 0.17, 1],
                    "metallicFactor": 0.65,
                    "roughnessFactor": 0.31,
                },
            },
        ],
        "images": embedded,
        "textures": [{"source": i} for i in range(3)],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    document = json.dumps(gltf, separators=(",", ":")).encode()
    document += b" " * (-len(document) % 4)
    with (OUT / "fireside-dice.glb").open("wb") as asset:
        asset.write(struct.pack("<4sII", b"glTF", 2, 28 + len(document) + len(blob)))
        asset.write(struct.pack("<I4s", len(document), b"JSON") + document)
        asset.write(struct.pack("<I4s", len(blob), b"BIN\0") + blob)


if __name__ == "__main__":
    build()
