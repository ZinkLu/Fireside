"""Require an access credential for non-loopback listeners."""

from __future__ import annotations

import logging

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.net import hostname_of, is_loopback_name

logger = logging.getLogger(__name__)


def is_loopback_bind(bind: str) -> bool:
    return is_loopback_name(hostname_of(bind))


def startup_guard(bind: str, token: str | None) -> None:
    if is_loopback_bind(bind):
        logger.debug("startup guard: loopback bind %s", bind)
        return
    if not token:
        logger.error("startup refused: non-loopback bind %s without FIRESIDE_TOKEN", bind)
        raise DomainError(
            ErrorCode.E_VALIDATION, "Set FIRESIDE_TOKEN before listening on a non-loopback address", {"bind": bind}
        )
    logger.info("startup guard: non-loopback bind %s with access token configured", bind)
