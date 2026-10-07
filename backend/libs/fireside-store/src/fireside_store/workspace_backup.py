"""工作空间归档：数据库在线快照 + 原素材 + 导入/导出源产物 + 校验清单。

恢复先在系统临时目录完整验证，再在目标各目录旁准备替换内容；替换失败回滚所有已替换路径。
调用方必须持有 DatabaseProcessLock，确保恢复期间没有服务或并行恢复。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import tempfile
import uuid
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Literal

from fireside_export.domain.job import ExportJob
from fireside_import.domain.job import ImportJob
from fireside_kernel.errors import DomainError, ValidationError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine, inspect, select

from fireside_store.database import Database
from fireside_store.entities.media import MediaAssetEntity
from fireside_store.entities.publication import WorkVersionEntity
from fireside_store.entities.transfer import ExportEntity, ImportEntity
from fireside_store.orm.engine import sqlite_url

logger = logging.getLogger(__name__)

_MANIFEST = "manifest.json"
_DATABASE = "database/fireside.db"
_MAX_ARCHIVE_BYTES = 10 * 1024**3
_CHUNK = 1024 * 1024


class BackupFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: str
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class BackupManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    format: Literal["fireside-workspace"] = "fireside-workspace"
    version: Literal[1] = 1
    created_at: datetime
    files: tuple[BackupFile, ...]


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _safe_archive_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (
        not value
        or "\\" in value
        or "\0" in value
        or path.is_absolute()
        or ".." in path.parts
        or path.as_posix() != value
    ):
        raise ValidationError("备份包包含不合法路径")
    if value != _DATABASE and path.parts[0] not in {"blobs", "imports", "exports", "publications"}:
        raise ValidationError("备份包包含不支持的文件")
    return path


@dataclass(frozen=True, kw_only=True)
class WorkspaceBackup:
    db: Database
    blobs: Path
    exports: Path
    imports: Path
    publications: Path | None = None

    @property
    def publication_root(self) -> Path:
        return self.publications or self.db.path.parent / "publications"

    @staticmethod
    def _require_file(staging: Path, root: str, ref: str) -> Path:
        path = PurePosixPath(ref)
        target = staging / root / path
        if (
            "\\" in ref
            or len(path.parts) != 2
            or any(part in (".", "..") for part in path.parts)
            or path.is_absolute()
            or not target.is_file()
        ):
            raise ValidationError("备份中的原件或产物缺失", {"path": f"{root}/{ref}"})
        return target

    def _validate_staged(self, staging: Path) -> None:
        self.db.validate_source(staging / _DATABASE)
        engine = create_engine(sqlite_url(staging / _DATABASE, driver="pysqlite"))
        try:
            with engine.connect() as conn:
                refs = conn.execute(select(MediaAssetEntity.blob_ref, MediaAssetEntity.size_bytes)).all()
                imports = conn.execute(select(ImportEntity.data)).scalars().all()
                exports = conn.execute(select(ExportEntity.data)).scalars().all()
                versions = (
                    conn.execute(select(WorkVersionEntity.data)).scalars().all()
                    if inspect(conn).has_table("work_versions")
                    else []
                )
        finally:
            engine.dispose()
        for version in versions:
            for ref in (version.document_ref, version.bundle_ref, version.reading_ref):
                self._require_file(staging, "publications", ref)
        self._validate_originals(staging, imports, exports)
        for ref, expected_size in refs:
            if not isinstance(ref, str) or len(ref) != 64 or any(c not in "0123456789abcdef" for c in ref):
                raise ValidationError("备份数据库中的素材标识不正确")
            blob = staging / "blobs" / "sha256" / ref[:2] / ref[2:4] / ref
            if not blob.is_file() or blob.stat().st_size != expected_size or _digest(blob) != ref:
                raise ValidationError("备份素材缺失或内容校验未通过", {"blob_ref": ref})

    def _validate_originals(self, staging: Path, imports: Sequence[ImportJob], exports: Sequence[ExportJob]) -> None:
        for job in imports:
            if job.source.stored_ref:
                original = self._require_file(staging, "imports", job.source.stored_ref)
                if original.stat().st_size != job.source.size_bytes or _digest(original) != job.source.sha256:
                    raise ValidationError("备份导入原件与数据库记录不一致")
        for job in exports:
            for ref in (job.document_ref, job.artifact_ref):
                if ref:
                    self._require_file(staging, "exports", ref)
            if job.artifact_ref and job.artifact:
                artifact = self._require_file(staging, "exports", job.artifact_ref)
                if artifact.stat().st_size != job.artifact.size_bytes:
                    raise ValidationError("备份导出产物与数据库记录不一致")

    def _pack(self, staging: Path, target: Path) -> Path:
        files: list[BackupFile] = []
        for path in sorted(staging.rglob("*")):
            if path.is_symlink():
                raise ValidationError("工作空间包含符号链接，无法打包")
            if path.is_file():
                files.append(
                    BackupFile(
                        path=path.relative_to(staging).as_posix(), size=path.stat().st_size, sha256=_digest(path)
                    )
                )
        if sum(item.size for item in files) > _MAX_ARCHIVE_BYTES:
            raise ValidationError("工作空间备份超过 10 GB，请先整理产物")
        manifest = BackupManifest(created_at=datetime.now(UTC), files=tuple(files))
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".workspace-backup-", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for item in files:
                    archive.write(staging / item.path, item.path)
                archive.writestr(_MANIFEST, manifest.model_dump_json(indent=2))
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        logger.info("workspace backed up: %s (%d files)", target, len(files))
        return target

    @staticmethod
    def _copy_tree(source: Path, target: Path) -> None:
        if source.exists():
            if source.is_symlink() or any(path.is_symlink() for path in source.rglob("*")):
                raise ValidationError("工作空间包含符号链接，无法打包")
            shutil.copytree(source, target, dirs_exist_ok=True)
        else:
            target.mkdir(parents=True, exist_ok=True)

    async def backup(self, target: str | Path) -> Path:
        target = Path(target).expanduser().resolve()
        if target == self.db.path.resolve() or any(
            root.resolve() in target.parents for root in (self.blobs, self.exports, self.imports, self.publication_root)
        ):
            raise ValidationError("备份文件不能放在数据库或素材/产物目录内")
        with tempfile.TemporaryDirectory(prefix="fireside-workspace-", dir=tempfile.gettempdir()) as directory:
            staging = Path(directory)
            (staging / "database").mkdir()
            await self.db.backup(staging / _DATABASE)
            await asyncio.to_thread(self._copy_tree, self.blobs / "sha256", staging / "blobs" / "sha256")
            await asyncio.to_thread(self._copy_tree, self.exports, staging / "exports")
            await asyncio.to_thread(self._copy_tree, self.imports, staging / "imports")
            await asyncio.to_thread(self._copy_tree, self.publication_root, staging / "publications")
            await asyncio.to_thread(self._validate_staged, staging)
            return await asyncio.to_thread(self._pack, staging, target)

    def _unpack(self, source: Path, staging: Path) -> None:  # noqa: C901 - 恢复边界在一个上下文中校验完整归档
        try:
            with zipfile.ZipFile(source) as archive:
                infos = archive.infolist()
                names = [info.filename for info in infos]
                if len(names) != len(set(names)) or _MANIFEST not in names:
                    raise ValidationError("备份包缺少清单或包含重复文件")
                if archive.getinfo(_MANIFEST).file_size > 4 * _CHUNK:
                    raise ValidationError("备份清单过大")
                manifest = BackupManifest.model_validate_json(archive.read(_MANIFEST))
                listed = {item.path: item for item in manifest.files}
                if (
                    len(listed) != len(manifest.files)
                    or set(names) != set(listed) | {_MANIFEST}
                    or _DATABASE not in listed
                ):
                    raise ValidationError("备份清单与文件不一致")
                if sum(item.size for item in listed.values()) > _MAX_ARCHIVE_BYTES:
                    raise ValidationError("备份解压后超过 10 GB")
                for name, item in listed.items():
                    relative = _safe_archive_path(name)
                    info = archive.getinfo(name)
                    if (
                        info.is_dir()
                        or (info.external_attr >> 16) & 0o170000 == 0o120000
                        or info.file_size != item.size
                    ):
                        raise ValidationError("备份文件类型或大小不正确")
                    target = staging / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    hasher = hashlib.sha256()
                    size = 0
                    with archive.open(info) as input_file, target.open("wb") as output_file:
                        for chunk in iter(lambda: input_file.read(_CHUNK), b""):
                            size += len(chunk)
                            if size > item.size:
                                raise ValidationError("备份文件大小超过清单")
                            hasher.update(chunk)
                            output_file.write(chunk)
                    if size != item.size or hasher.hexdigest() != item.sha256:
                        raise ValidationError("备份文件内容校验未通过", {"path": name})
                    if relative.parts[0] == "blobs" and (
                        relative.parts[:2] != ("blobs", "sha256") or relative.name != item.sha256
                    ):
                        raise ValidationError("备份素材内容标识不正确")
            self._validate_staged(staging)
        except DomainError:
            raise
        except Exception as exc:  # noqa: BLE001 - 所有坏包在更改目标前拒绝
            raise ValidationError("无法读取工作空间备份包") from exc

    def _replace(self, staging: Path) -> None:
        identifier = uuid.uuid4().hex
        destinations = [
            (staging / "blobs", self.blobs),
            (staging / "exports", self.exports),
            (staging / "imports", self.imports),
            (staging / "publications", self.publication_root),
            (staging / _DATABASE, self.db.path),
        ]
        prepared: list[tuple[Path, Path, Path]] = []
        applied: list[tuple[Path, Path, bool]] = []
        try:
            for source, target in destinations:
                target = target.expanduser().resolve()
                target.parent.mkdir(parents=True, exist_ok=True)
                fresh = target.parent / f".{target.name}.restore-new-{identifier}"
                old = target.parent / f".{target.name}.restore-old-{identifier}"
                prepared.append((fresh, target, old))
                if source.is_file():
                    shutil.copy2(source, fresh)
                else:
                    self._copy_tree(source, fresh)
            for fresh, target, old in prepared:
                existed = target.exists()
                if existed:
                    os.replace(target, old)
                applied.append((target, old, existed))
                os.replace(fresh, target)
            for suffix in ("-wal", "-shm"):
                Path(str(self.db.path) + suffix).unlink(missing_ok=True)
        except BaseException:
            for target, old, existed in reversed(applied):
                self._remove(target)
                if existed and old.exists():
                    os.replace(old, target)
            raise
        finally:
            for fresh, _target, old in prepared:
                self._remove(fresh)
                self._remove(old)

    @staticmethod
    def _remove(path: Path) -> None:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)

    async def restore(self, source: str | Path, *, before_backup: Path) -> None:
        with tempfile.TemporaryDirectory(prefix="fireside-workspace-restore-", dir=tempfile.gettempdir()) as directory:
            staging = Path(directory)
            await asyncio.to_thread(self._unpack, Path(source).expanduser().resolve(), staging)
            if self.db.path.exists():
                await self.backup(before_backup)
            await self.db.dispose()
            await asyncio.to_thread(self._replace, staging)
        logger.info("workspace restored from %s", source)
