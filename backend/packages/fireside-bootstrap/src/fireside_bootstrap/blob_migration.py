"""Backfill the workspace's local media blobs into the configured S3-compatible bucket."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from fireside_files.blobs import LocalFsBlobStore
from fireside_files.blobs_s3 import BackfillReport, S3BlobStore, backfill_local_to_s3
from fireside_kernel.errors import ValidationError

if TYPE_CHECKING:
    from fireside_bootstrap.container import Container


async def migrate_blobs_to_s3(c: Container) -> BackfillReport:
    """Copy local originals and renditions into the bucket the container's blob store writes to.

    The container must run with ``storage.backend: s3``. Reads keep falling back to the local directory until the
    operator turns ``storage.s3.fallback_local`` off; this command is what makes that safe.
    """
    cfg = c.config
    target = c.blobs
    if cfg.storage.backend != "s3" or not isinstance(target, S3BlobStore):
        raise ValidationError(
            "storage.backend is not s3; configure the bucket before migrating", {"backend": cfg.storage.backend}
        )
    source = LocalFsBlobStore(Path(cfg.storage.blobs_dir or c.home / "blobs"), clean_tmp=False, initialize=False)
    return await asyncio.to_thread(backfill_local_to_s3, source, target)


__all__ = ["BackfillReport", "migrate_blobs_to_s3"]
