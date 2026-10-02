"""作业级产物存储（14-store.md §4.13，10-export.md §4.9）：``<root>/<job_id>/<filename>``。

与内容寻址的 BlobStore 目录独立；产物可被覆盖重渲染。写入先落临时文件再 ``os.replace``（不留半个产物）；
拒绝 ``..``、绝对路径与目录分隔符逃逸。导出（exports/）与导入原件（imports/）各用一个实例。
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from fireside_kernel.errors import ValidationError

logger = logging.getLogger(__name__)


def _check_part(part: str, what: str) -> str:
    if not part or part in (".", "..") or "/" in part or "\\" in part or "\x00" in part:
        raise ValidationError(f"不合法的{what}", {what: part})
    if Path(part).is_absolute() or PurePosixPath(part).is_absolute() or (len(part) > 1 and part[1] == ":"):
        raise ValidationError(f"不合法的{what}", {what: part})
    return part


class LocalArtifactStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ 定位
    def ref_for(self, job_id: str, filename: str) -> str:
        return f"{_check_part(job_id, 'job_id')}/{_check_part(filename, 'filename')}"

    def path(self, ref: str) -> Path:
        if not ref or ref.startswith(("/", "\\")) or Path(ref).is_absolute():
            raise ValidationError("不合法的产物路径", {"ref": ref})
        parts = ref.replace("\\", "/").split("/")
        if len(parts) != 2:
            raise ValidationError("不合法的产物路径", {"ref": ref})
        job_id, filename = (_check_part(p, "ref") for p in parts)
        p = (self.root / job_id / filename).resolve()
        if self.root not in p.parents:
            raise ValidationError("不合法的产物路径", {"ref": ref})
        return p

    # ------------------------------------------------------------ 读写
    def put(self, job_id: str, filename: str, data: bytes, mime: str = "application/octet-stream") -> str:
        ref = self.ref_for(job_id, filename)
        target = self.path(ref)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.parent / f".tmp-{uuid.uuid4().hex}"
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, target)
        except Exception:
            logger.exception("artifact write failed ref=%s", ref)
            tmp.unlink(missing_ok=True)
            raise
        logger.info("artifact stored ref=%s bytes=%d mime=%s", ref, len(data), mime)
        return ref

    def open(self, ref: str) -> BinaryIO:
        return open(self.path(ref), "rb")

    def read(self, ref: str) -> bytes:
        return self.path(ref).read_bytes()

    def size(self, ref: str) -> int:
        return self.path(ref).stat().st_size

    def exists(self, ref: str) -> bool:
        try:
            return self.path(ref).is_file()
        except ValidationError:
            return False

    def delete_job(self, job_id: str) -> None:
        d = (self.root / _check_part(job_id, "job_id")).resolve()
        if self.root in d.parents and d.is_dir():
            shutil.rmtree(d)
            logger.info("artifact dir removed job=%s", job_id)
