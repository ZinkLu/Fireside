"""Service health checks."""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends

from fireside.server.container import ServerContainer
from fireside.server.deps import get_container, owner_only

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])
VERSION = "0.2.0"


@router.get("/health", operation_id="health_get")
async def health() -> dict[str, Any]:
    return {"status": "ok", "version": VERSION}


@router.get("/doctor", operation_id="health_doctor", dependencies=[Depends(owner_only)])
async def doctor(c: ServerContainer = Depends(get_container)) -> dict[str, Any]:
    from fireside.bootstrap.doctor import run_checks

    return {"checks": [asdict(x) for x in await run_checks(c, static_dir=c.static_dir)]}
