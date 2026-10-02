"""启动守卫（AC-ACC-01）：非回环绑定且无 FIRESIDE_TOKEN → 拒绝启动。"""

from __future__ import annotations

import logging

from fireside_kernel.errors import DomainError, ErrorCode

logger = logging.getLogger(__name__)

LOOPBACK_BINDS = frozenset({"127.0.0.1", "::1", "localhost", "[::1]"})


def is_loopback_bind(bind: str) -> bool:
    host = bind.strip()
    if host.startswith("[") and "]" in host:
        host = host[: host.index("]") + 1]
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host.lower() in LOOPBACK_BINDS


def startup_guard(bind: str, token: str | None) -> None:
    if is_loopback_bind(bind):
        logger.debug("startup guard: loopback bind %s", bind)
        return
    if not token:
        logger.error("startup refused: non-loopback bind %s without FIRESIDE_TOKEN", bind)
        raise DomainError(ErrorCode.E_VALIDATION, "监听非本机地址时必须设置访问口令（FIRESIDE_TOKEN）", {"bind": bind})
    logger.info("startup guard: non-loopback bind %s with access token configured", bind)
