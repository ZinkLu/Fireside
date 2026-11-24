"""Normalize hosts and identify local network addresses."""

from __future__ import annotations

import ipaddress
import socket

# Loopback hostnames accepted in bind addresses and Host headers.
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


def hostname_of(netloc: str) -> str:
    """Extract a hostname from a host header."""
    host = netloc.rsplit("@", 1)[-1].strip()
    if host.startswith("["):
        end = host.find("]")
        return (host[: end + 1] if end != -1 else host).lower()
    if host.count(":") > 1:  # A bare IPv6 address has no port.
        return host.lower()
    return host.split(":", 1)[0].lower()


def is_ip_literal(hostname: str) -> bool:
    """Recognize IPv4 and IPv6 literals."""
    try:
        ipaddress.ip_address(hostname.strip("[]"))
    except ValueError:
        return False
    return True


def is_loopback_name(hostname: str) -> bool:
    """Check the host against loopback names and addresses."""
    if hostname in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(hostname.strip("[]")).is_loopback
    except ValueError:
        return False


def lan_address() -> str | None:
    """Get a LAN address suitable for local invite links."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            address = sock.getsockname()[0]
    except OSError:
        return None
    return None if is_loopback_name(address) else address


__all__ = ["LOOPBACK_NAMES", "hostname_of", "is_ip_literal", "is_loopback_name", "lan_address"]
