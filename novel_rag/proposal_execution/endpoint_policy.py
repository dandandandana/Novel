"""Proposal provider transport endpoint policy.

An endpoint is ready-eligible only when it is an explicitly allowlisted base
URL, an HTTPS URL, or an HTTP URL on a loopback address.  Plain HTTP to any
other host is refused because the provider API key must never cross the
network in cleartext to an arbitrary host.
"""

from __future__ import annotations

import ipaddress
from typing import AbstractSet
from urllib.parse import urlsplit

# Explicit allowlist of operator-trusted base URLs.  The default provider is
# allowlisted explicitly; additional trusted gateways can be injected via the
# ``allowlist`` parameter (tests) or extended here.
DEFAULT_ALLOWED_BASE_URLS: frozenset[str] = frozenset({"https://api.deepseek.com"})

_LOOPBACK_NAMES = frozenset({"localhost"})


def endpoint_allowed(
    base_url: str,
    *,
    allowlist: AbstractSet[str] = DEFAULT_ALLOWED_BASE_URLS,
) -> bool:
    """Return True only for allowlisted, HTTPS, or loopback-HTTP endpoints."""
    candidate = base_url.strip().rstrip("/")
    if not candidate:
        return False
    if candidate in allowlist:
        return True
    parts = urlsplit(candidate)
    if parts.scheme == "https":
        return True
    if parts.scheme != "http":
        return False
    host = parts.hostname
    if host is None:
        return False
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback


__all__ = ["DEFAULT_ALLOWED_BASE_URLS", "endpoint_allowed"]