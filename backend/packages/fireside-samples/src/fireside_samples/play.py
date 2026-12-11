"""Distribution and discovery of bundled adventures."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path, PurePosixPath

from fireside_docs.document import markdown_excerpt
from fireside_kernel.errors import NotFound
from fireside_kernel.errors import ValidationError as DomainValidationError
from fireside_kernel.front_matter import normalize_newlines, split_front_matter
from pydantic import BaseModel, ConfigDict, Field

from fireside_authoring.markdown.entry import parse_entry_file
from fireside_authoring.service.packages import parse_asset_manifest
from fireside_models.media import AvatarFile

logger = logging.getLogger(__name__)

#: A sample directory is identified by its Markdown manifest.
MANIFEST = "module.md"
#: Bundled sample media files live under this directory, matching the portable module archive layout.
ASSETS_DIR = "assets"
#: Maximum number of Markdown files per sample.
MAX_FILES = 500


class PlaySampleSpec(BaseModel):
    """Adventure catalog metadata."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = ""
    license_note: str = ""
    #: Optional rule system declared by the bundled rule folder.
    rules: str = ""
    #: Rule directory under rules/ to install before the adventure.
    rule_folder: str = ""
    world_folder: str = ""
    #: Optional cover archive path declared in module.md front matter (for example assets/cover.png).
    cover_ref: str | None = None


class PlaySample(BaseModel):
    spec: PlaySampleSpec
    #: Markdown paths and text sorted by relative path.
    files: list[tuple[str, str]]
    #: Bundled media files under assets/, keyed by relative POSIX path.
    asset_files: dict[str, bytes] = Field(default_factory=dict)


def _root() -> Traversable:
    return resources.files("fireside_samples") / "play"


def _private_root() -> Path | None:
    raw = os.environ.get("FIRESIDE_PRIVATE_SAMPLES", "")
    if not raw:
        return None
    root = Path(raw).expanduser()
    return root if root.is_dir() else None


def _play_roots() -> list[Traversable]:
    roots: list[Traversable] = []
    private = _private_root()
    if private is not None and (private / "play").is_dir():
        roots.append(private / "play")
    roots.append(_root())
    return roots


def _content_roots(directory: str) -> list[Traversable]:
    roots: list[Traversable] = []
    private = _private_root()
    if private is not None and (private / directory).is_dir():
        roots.append(private / directory)
    roots.append(resources.files("fireside_samples") / directory)
    return roots


def _sample_folder(name: str) -> Traversable | None:
    if not name or "/" in name or name.startswith("."):
        return None
    for root in _play_roots():
        folder = root / name
        if folder.is_dir() and (folder / MANIFEST).is_file():
            return folder
    return None


def _spec(folder: Traversable, manifest: str) -> PlaySampleSpec:
    name = folder.name
    front, _seed = split_front_matter(f"{name}/{MANIFEST}", normalize_newlines(manifest))

    def value(key: str) -> str:
        raw = front.get(key)
        return "" if raw is None else str(raw).strip()

    raw_cover = front.get("cover_ref")
    if raw_cover is not None and not isinstance(raw_cover, str):
        raise DomainValidationError("Invalid sample cover reference", {"sample": name})
    cover_ref = raw_cover.strip() or None if isinstance(raw_cover, str) else None
    description = value("sample_description") or value("description")
    if "front_page" in front:
        path = front["front_page"]
        if not isinstance(path, str) or not path.endswith(".md") or "\\" in path:
            raise DomainValidationError("Invalid sample title page path")
        relative = PurePosixPath(path)
        if relative.is_absolute() or ".." in relative.parts or relative.as_posix() != path or path == MANIFEST:
            raise DomainValidationError("Invalid sample title page path")
        source = folder.joinpath(*relative.parts)
        if not source.is_file():
            raise DomainValidationError("Missing sample title page")
        page = parse_entry_file(path, source.read_text(encoding="utf-8"))
        if page.doc_type != "text" or page.source:
            raise DomainValidationError("The sample title page must be a local text document")
        description, cover_ref = markdown_excerpt(page.body), page.avatar_ref
    return PlaySampleSpec(
        name=name,
        title=value("title") or name,
        description=description,
        license_note=value("sample_license") or value("license"),
        rules=value("rules"),
        rule_folder=value("rule_folder"),
        world_folder=value("world_folder"),
        cover_ref=cover_ref,
    )


def _markdown_files(folder: Traversable, prefix: str = "") -> list[tuple[str, str]]:
    files: list[tuple[str, str]] = []
    for item in sorted(folder.iterdir(), key=lambda entry: entry.name):
        if item.name.startswith("."):
            continue
        if not prefix and item.is_dir() and item.name == ASSETS_DIR:
            continue
        path = f"{prefix}{item.name}"
        if item.is_dir():
            files.extend(_markdown_files(item, f"{path}/"))
        elif item.is_file() and item.name.lower().endswith(".md"):
            files.append((path, item.read_text(encoding="utf-8")))
    return files


def _asset_files(folder: Traversable, prefix: str = "") -> dict[str, bytes]:
    if not prefix:
        assets_dir = folder / ASSETS_DIR
        if not assets_dir.is_dir():
            return {}
        return _asset_files(assets_dir, f"{ASSETS_DIR}/")
    assets: dict[str, bytes] = {}
    for item in sorted(folder.iterdir(), key=lambda entry: entry.name):
        if item.name.startswith("."):
            continue
        path = f"{prefix}{item.name}"
        if item.is_dir():
            assets.update(_asset_files(item, f"{path}/"))
        elif item.is_file():
            assets[path] = item.read_bytes()
    return assets


def _read(folder: Traversable) -> PlaySample:
    name = folder.name
    files = _markdown_files(folder)
    if len(files) > MAX_FILES:
        raise DomainValidationError(f"Sample {name} exceeds {MAX_FILES} files", {"sample": name})
    return PlaySample(spec=_spec(folder, dict(files)[MANIFEST]), files=files, asset_files=_asset_files(folder))


def list_play_samples() -> list[PlaySampleSpec]:
    by_name: dict[str, PlaySampleSpec] = {}
    for root in _play_roots():
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir(), key=lambda item: item.name):
            manifest = folder / MANIFEST
            if folder.is_dir() and manifest.is_file() and folder.name not in by_name:
                try:
                    by_name[folder.name] = _spec(folder, manifest.read_text(encoding="utf-8"))
                except DomainValidationError as exc:
                    logger.warning("Invalid sample catalog entry %s: %s", folder.name, exc)
                    by_name[folder.name] = PlaySampleSpec(name=folder.name, title=folder.name)
    return [by_name[name] for name in sorted(by_name)]


def load_play_sample(name: str) -> PlaySample:
    folder = _sample_folder(name)
    if folder is None:
        raise NotFound("sample", name, f"Unknown sample {name}")
    return _read(folder)


def has_play_sample(name: str) -> bool:
    return _sample_folder(name) is not None


def load_sample_cover(name: str) -> AvatarFile | None:
    """Read and validate the declared cover asset of a bundled sample without loading all sample files."""
    folder = _sample_folder(name)
    if folder is None:
        return None
    manifest = (folder / MANIFEST).read_text(encoding="utf-8")
    front, _ = split_front_matter(f"{name}/{MANIFEST}", normalize_newlines(manifest))
    cover_path = _spec(folder, manifest).cover_ref
    if not cover_path:
        return None
    path = PurePosixPath(cover_path)
    if (
        path.is_absolute()
        or ".." in path.parts
        or len(path.parts) < 2
        or path.parts[0] != ASSETS_DIR
        or path.as_posix() != cover_path
    ):
        raise DomainValidationError("Invalid sample cover path", {"sample": name, "path": cover_path})
    declared = front.get("assets")
    if not isinstance(declared, Mapping) or cover_path not in declared:
        raise DomainValidationError(
            "Sample cover is missing from assets manifest", {"sample": name, "path": cover_path}
        )
    target: Traversable = folder
    for part in path.parts:
        target = target / part
    if not target.is_file():
        raise DomainValidationError("Missing sample cover file", {"sample": name, "path": cover_path})
    assets = parse_asset_manifest({"assets": {cover_path: declared[cover_path]}}, {cover_path: target.read_bytes()})
    return assets[cover_path]


def load_rule_folder(spec: PlaySampleSpec) -> list[tuple[str, str]] | None:
    return _load_folder(spec.rule_folder, "rules", "rule.md")


def load_world_folder(spec: PlaySampleSpec) -> list[tuple[str, str]] | None:
    return _load_folder(spec.world_folder, "worlds", "world.md")


def _load_folder(name: str, directory: str, manifest: str) -> list[tuple[str, str]] | None:
    if not name:
        return None
    if name.startswith(".") or "/" in name or chr(92) in name:
        raise DomainValidationError("Invalid content folder", {"folder": name})
    for root in _content_roots(directory):
        folder = root / name
        if folder.is_dir() and (folder / manifest).is_file():
            return _markdown_files(folder)
    raise DomainValidationError("Missing content folder", {"folder": name})


__all__ = [
    "ASSETS_DIR",
    "MANIFEST",
    "PlaySample",
    "PlaySampleSpec",
    "has_play_sample",
    "list_play_samples",
    "load_play_sample",
    "load_rule_folder",
    "load_sample_cover",
    "load_world_folder",
]
