"""Host and origin validation for HTTP and WebSocket requests."""

from __future__ import annotations

from urllib.parse import urlsplit

from fireside_kernel.net import LOOPBACK_NAMES, hostname_of, is_ip_literal

from fireside_bootstrap.config import FiresideConfig

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def allowed_host_names(config: FiresideConfig) -> frozenset[str]:
    names = set(LOOPBACK_NAMES)
    names.add(hostname_of(config.server.bind))
    if config.access.public_base_url:
        names.add(hostname_of(urlsplit(config.access.public_base_url).netloc))
    for origin in config.server.realtime.allowed_origins:
        names.add(hostname_of(urlsplit(origin).netloc))
    names.update(hostname_of(item) for item in config.server.allowed_hosts)
    names.discard("")
    return frozenset(names)


def host_allowed(host_header: str | None, config: FiresideConfig) -> bool:
    if not host_header:
        return False
    name = hostname_of(host_header)
    return is_ip_literal(name) or name in allowed_host_names(config)


def origin_allowed(origin: str | None, host_header: str | None, config: FiresideConfig) -> bool:
    """Validate browser origins against the current host and trusted origins."""
    if origin is None:
        return True
    if origin in config.server.realtime.allowed_origins:
        return True
    if origin == "null":
        return False
    netloc = urlsplit(origin).netloc
    if not netloc or not host_header:
        return False
    if netloc.lower() == host_header.lower():
        return True
    return hostname_of(netloc) in allowed_host_names(config)


def request_origin_ok(method: str, origin: str | None, host_header: str | None, config: FiresideConfig) -> bool:
    """Check origin on state-changing HTTP methods."""
    if method.upper() in _SAFE_METHODS:
        return True
    return origin_allowed(origin, host_header, config)


__all__ = ["allowed_host_names", "host_allowed", "origin_allowed", "request_origin_ok"]
