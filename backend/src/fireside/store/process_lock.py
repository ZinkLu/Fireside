"""Exclusive process lock for database writers."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import BinaryIO

from fireside_kernel.errors import ErrorCode, PreconditionFailed

logger = logging.getLogger(__name__)


class DatabaseProcessLock:
    def __init__(self, database: str | Path) -> None:
        self.database = Path(database).expanduser().resolve()
        self.path = Path(f"{self.database}.serve.lock")
        self._handle: BinaryIO | None = None

    def acquire(self) -> None:
        if self._handle is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                if self.path.stat().st_size == 0:
                    handle.write(b"\0")
                    handle.flush()
                    handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise PreconditionFailed(
                ErrorCode.E_STORAGE_LOCKED,
                "Another writer is using this database",
                {"database": str(self.database)},
            ) from exc
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()).encode("ascii"))
        handle.flush()
        self._handle = handle
        logger.info("database process lock acquired: %s", self.database)

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
        logger.info("database process lock released: %s", self.database)
