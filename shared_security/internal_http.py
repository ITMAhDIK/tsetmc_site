"""Safe HTTP primitives for trusted service-to-service calls."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, build_opener


class NoRedirectHandler(HTTPRedirectHandler):
    """Never forward service credentials through an HTTP redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_internal_service_base_url(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("internal service URL is required")
    parsed = urlsplit(value.strip())
    host = (parsed.hostname or "").rstrip(".").lower()
    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("invalid internal service URL")
    if host in {"localhost", "localhost.localdomain", "metadata.google.internal"} or host.endswith(".localhost"):
        raise ValueError("internal service URL host is not allowed")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and (
        address.is_loopback or address.is_link_local or address.is_unspecified
        or address.is_multicast or address.is_reserved
    ):
        raise ValueError("internal service URL host is not allowed")
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("invalid internal service URL port") from None
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("invalid internal service URL port")
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))


def service_urlopen(request, *, timeout: float):
    """Open an HTTP request without following redirects."""
    return build_opener(NoRedirectHandler).open(request, timeout=timeout)
