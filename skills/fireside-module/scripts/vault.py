"""Translate an Obsidian module folder without changing the author's notes."""

from __future__ import annotations

import hashlib
import io
import mimetypes
import re
import zipfile
from pathlib import Path, PurePosixPath

from fireside_docs.body_images import extract_body_archive_paths
from fireside_docs.wiki_grammar import attribute_targets, targets
from fireside_kernel.front_matter import split_front_matter
from library import active, schema, workshop, world

from fireside_authoring.markdown.entry import file_text
from fireside_authoring.markdown.module import module_sources, parse_module_sources
from fireside_authoring.service import packages
from fireside_authoring.service.references import build_link_catalog, validate_names
from fireside_models.world import document_paths

ROOT = "module.md"
SNAPSHOTS = (".fireside/rule.json", ".fireside/worlds.json")
IMAGE = re.compile(r"^!\[\[([^|\]]+)(?:\|([^\]]+))?\]\]$")
LOCAL_MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\((?:\./)?assets/")
MANIFEST = {
    "title",
    "rules",
    "front_page",
    "source_world_id",
    "library_world_ids",
    "world_sources",
    "rule_snapshot_id",
    "world_name",
    "description",
    "license",
    "tree_order",
    "cover_ref",
    "assets",
    "include",
}


def read(folder, name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or path.as_posix() != name:
        raise ValueError(f"Invalid path {name!r}")
    p = folder
    for part in path.parts:
        p = p / part
        if p.is_symlink() or (part.startswith(".") and name not in SNAPSHOTS):
            raise ValueError(f"Excluded or linked path {name!r}")
    if not p.is_file():
        raise ValueError(f"Missing file {name!r} under {folder}")
    if p.stat().st_size > 64 * 1024 * 1024:
        raise ValueError(f"File exceeds 64 MiB: {name}")
    return p.read_bytes()


def note(folder, name):
    text = read(folder, name).decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    meta, body = split_front_matter(name, text)
    for key in ("tags", "cssclasses", "cssclass"):
        meta.pop(key, None)
    return meta, body


def selected_notes(chosen):
    if not isinstance(chosen, list) or not all(isinstance(v, str) and v.lower().endswith(".md") for v in chosen):
        raise ValueError("include must list relative Markdown paths")
    if len(set(chosen)) != len(chosen):
        raise ValueError("include must list each document once")
    for v in chosen:
        if v.startswith(("assets/", "__MACOSX/")) or PurePosixPath(v).name == ROOT:
            raise ValueError(f"Invalid document path {v}")
    return chosen


def documents(folder, front):
    if "include" in front:
        return selected_notes(front.pop("include"))
    result = []
    for path in folder.rglob("*"):
        rel = path.relative_to(folder)
        if rel.parts[0] in {"assets", "__MACOSX"} or any(p.startswith(".") for p in rel.parts):
            continue
        if path.is_symlink():
            raise ValueError(f"Symlink in module folder: {rel}")
        if path == folder / ROOT or path.suffix.lower() != ".md" or not path.is_file():
            continue
        if path.name == ROOT:
            raise ValueError(f"Nested module {rel}. Choose one module folder or set include.")
        result.append(rel.as_posix())
    return sorted(result)


def embed_image(text, folder, assets):
    match = IMAGE.fullmatch(text)
    if not match:
        raise ValueError(f"Put each image embed on its own line: {text[:75]}")
    name, label = match.groups()
    if "/" not in name:
        name = "assets/" + name
    if not name.startswith("assets/") or Path(name).suffix.lower() not in (".png", ".jpeg", ".jpg", ".webp"):
        raise ValueError(f"Use a PNG, JPEG or WebP under assets/ for {name!r}. Use ordinary links for notes.")
    data = read(folder, name)
    target = name
    if name not in extract_body_archive_paths(f"![image]({name})"):
        target = "assets/" + hashlib.sha256(data).hexdigest()[:24] + Path(name).suffix.lower()
    assets[target] = data
    alt = label if label and not label.isdecimal() else Path(name).stem
    return f"![{alt}]({target})"


def body_images(body, folder, assets):
    lines = body.splitlines(keepends=True)
    expected = set()
    fence = None
    for i, line in enumerate(lines):
        text = line.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}", text):
                fence = None
            continue
        if marker := re.match(r"^(`{3,}|~{3,})", text):
            fence = marker[0]
            continue
        if "![[" in text:
            lines[i] = embed_image(text, folder, assets) + ("\n" if line.endswith("\n") else "")
        if LOCAL_MARKDOWN_IMAGE.search(lines[i]):
            targets = extract_body_archive_paths(lines[i])
            if not targets:
                raise ValueError("Use a standalone image paragraph with a simple assets/ filename or an Obsidian embed")
            expected.update(targets)
    rewritten = "".join(lines)
    if expected != extract_body_archive_paths(rewritten):
        raise ValueError("Surround each body image with blank lines")
    return rewritten


def local_entries(folder, names, sources, assets):
    files = []
    for path in names:
        meta, body = note(folder, path)
        source = meta.get("source")
        if isinstance(source, dict) and "world_id" in source:
            key = source.pop("world_id")
            if key not in sources or "snapshot_id" in source:
                raise ValueError(f"{path}: choose one bound world by world_id")
            source["snapshot_id"] = sources[key]
        if (
            isinstance(source, dict)
            and not source.get("overridden")
            and (body.strip() or meta.get("attributes") or meta.get("summary") or meta.get("avatar_ref"))
        ):
            raise ValueError(f"{path}: use source.overridden: true to retain local edits to a world entry")
        try:
            body = body_images(body, folder, assets)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        files.append((path, file_text(meta, body)))
    return files


def attribute_warnings(doc, kind):
    properties = {field.key: field for field in kind.properties}
    for key, value in doc.attributes.items():
        field = properties.get(key)
        if not field:
            yield f"{doc.name}: {key} is outside the declared {kind.key} schema"
        elif not field.accepts(value) or (field.options and field.kind == "select" and value not in field.options):
            yield f"{doc.name}: check {key} against its {field.kind} schema"


def check_content(content, rule):
    if not content.introduction.strip():
        raise ValueError("Write the public introduction on the local front_page")
    if not content.seated:
        raise ValueError("Add a character with meta.seat set to player or npc")
    catalog = build_link_catalog(content.entities, content.file_tree)
    folders = document_paths(content.file_tree)
    warnings = []

    def review(doc, body, where=(), extra=()):
        if "%%" in body or "<!--" in body:
            warnings.append(f"{doc}: comments travel with the text. Move private drafts outside this module.")
        for name in sorted(set(targets(body)).union(extra)):
            if not catalog.resolve(name, current_folder=where):
                warnings.append(
                    f"{doc}: unresolved or ambiguous local link [[{name}]]. Use an exact path or a local reference."
                )

    review(ROOT, content.seed)
    types = schema(rule)
    for doc in content.entities:
        validate_names(doc, content.entities, tree=content.file_tree)
        review(doc.name, doc.body_markdown, folders.get(doc.id, ()), attribute_targets(doc.attributes))
        if kind := types.doc_type(doc.doc_type):
            warnings.extend(attribute_warnings(doc, kind))
    return warnings


def validate_manifest(front):
    extra = set(front) - MANIFEST
    if extra:
        raise ValueError(f"Unknown module fields: {sorted(extra)}")
    title = front.get("title")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200 or not front.get("front_page"):
        raise ValueError("Set title (1–200 characters) and front_page in module.md")
    for key in ("rules", "source_world_id", "rule_snapshot_id", "front_page"):
        if key in front and not isinstance(front[key], str):
            raise ValueError(f"{key} must be a string in module.md")
    libraries = front.get("library_world_ids", [])
    if not isinstance(libraries, list) or not all(isinstance(x, str) and x for x in libraries):
        raise ValueError("library_world_ids must be a list of public world IDs")


async def assemble(folder, home):
    front, seed = note(folder, ROOT)
    validate_manifest(front)
    names = documents(folder, front)
    if len(names) > 499:
        raise ValueError("A module can have at most 499 notes plus module.md")
    if any((folder / p).exists() for p in SNAPSHOTS):
        if front.get("library_world_ids"):
            raise ValueError("An exported module already pins its worlds. Keep its original world_sources.")
        return existing(folder, front, seed, names)
    if front.get("world_sources"):
        raise ValueError("Missing .fireside/worlds.json. Restore it or select current worlds by ID.")
    if (
        front.get("rules")
        or front.get("source_world_id")
        or front.get("library_world_ids")
        or front.get("rule_snapshot_id")
    ):
        async with workshop(home) as c:
            return await compile_notes(folder, front, seed, names, c)
    return await compile_notes(folder, front, seed, names, None)


def media_files(folder, declared, needed, images):
    if not isinstance(declared, dict):
        raise ValueError("assets must be a manifest mapping")
    for path in needed:
        if not path.startswith("assets/"):
            raise ValueError(f"Keep local media under assets/: {path}")
        if path not in images:
            images[path] = read(folder, path)
        if path not in declared:
            mime = mimetypes.guess_type(path)[0]
            if not mime:
                raise ValueError(f"Add the MIME type to the asset manifest for {path}")
            declared[path] = {"name": Path(path).name, "mime": mime}
    if set(images) != set(needed):
        raise ValueError("Each embedded image must be a standalone paragraph with blank lines around it")
    return packages.parse_asset_manifest({"assets": declared}, images)


def existing(folder, front, seed, names):
    """An unpacked Fireside export already contains portable dependencies and a complete asset manifest."""
    images = {}
    files = local_entries(folder, names, {}, images)
    declared = front.setdefault("assets", {})
    media_files(folder, declared, set(declared) | set(images), images)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(ROOT, file_text(front, seed))
        for path, src in files:
            z.writestr(path, src)
        for path in SNAPSHOTS:
            if (folder / path).exists():
                z.writestr(path, read(folder, path))
        for path, raw in images.items():
            z.writestr(path, raw)
    return buf.getvalue()


async def compile_notes(folder, front, seed, names, c):
    primary = front.get("source_world_id")
    libraries = front.pop("library_world_ids", [])
    ids = ([primary] if primary else []) + libraries
    worlds = tuple([await world(c, key) for key in dict.fromkeys(ids)])
    if primary:
        front.setdefault("rules", worlds[0].edition.rules)
    rule = await active(c, front["rules"], front.get("rule_snapshot_id")) if front.get("rules") else None
    if front.get("rule_snapshot_id") and not rule:
        raise ValueError("A rule_snapshot_id needs its rules system")
    front["world_sources"] = [w.binding.model_dump() for w in worlds]
    sources = {w.binding.world_id: w.binding.snapshot_id for w in worlds}
    images = {}
    entries = local_entries(folder, names, sources, images)
    sources = module_sources([(ROOT, file_text(front, seed)), *entries])
    content = parse_module_sources(sources, schema(rule)).content
    for doc in content.entities:
        validate_names(doc, content.entities, tree=content.file_tree)
    needed = packages.module_archive_refs(content)
    files = media_files(folder, front.get("assets", {}), needed, images)
    packages.validate_module_assets(content, files)
    # Adapt local archive paths to the same media IDs the native exporter accepts.
    ids = {path: "med_vault_" + hashlib.sha256(path.encode()).hexdigest() for path in files}
    content = packages.bind_module_assets(content, ids)
    bundle = {ids[path]: asset for path, asset in files.items()}
    if c:
        await add_dependency_media(c, worlds, rule, bundle)
    return packages._pack(content, bundle, worlds, rule)


async def add_dependency_media(c, worlds, rule, bundle):
    service = await c.load(packages.ModulePackageService)
    for source in (*worlds, *([rule] if rule else [])):
        for doc in source.documents:
            for ref in packages._entity_assets(doc):
                if ref in bundle:
                    continue
                asset = await service.avatars.read(ref)
                if not asset:
                    raise ValueError(f"Missing workshop media {ref!r}")
                bundle[ref] = asset
