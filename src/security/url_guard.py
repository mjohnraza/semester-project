"""SSRF-safe outbound URL validation and bounded fetching.

Every server-side fetch of a user- or web-supplied URL goes through
:func:`validate_outbound_url` and :func:`safe_fetch`. The guard:

* allows only ``http``/``https`` URLs with no embedded credentials,
* rejects well-known local hostnames and any literal or resolved address in a
  loopback, private, link-local, multicast, reserved or unspecified range,
* re-validates every redirect hop instead of following redirects blindly,
* caps response size and never streams more than ``max_bytes`` into memory.
"""
from __future__ import annotations

import ipaddress
import logging
import socket
from dataclasses import dataclass
from typing import Optional, Sequence
from urllib.parse import urlparse

import httpx

from src.config import settings

logger = logging.getLogger(__name__)

ALLOWED_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata",
    "metadata.google.internal",
    "metadata.google.com",
}
_MAX_URL_LENGTH = 2048


class BlockedURLError(ValueError):
    """Raised when a URL is malformed or targets a disallowed host."""


@dataclass
class FetchResult:
    """Bounded result of a guarded HTTP fetch."""

    url: str
    final_url: str
    status_code: int
    text: str
    content_type: str

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


def _is_blocked_ip(address: ipaddress._BaseAddress) -> bool:
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def _resolve_host(hostname: str, port: int) -> Sequence[str]:
    try:
        infos = socket.getaddrinfo(hostname, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise BlockedURLError(f"Could not resolve host '{hostname}'.") from exc
    return [info[4][0] for info in infos]


def validate_outbound_url(
    url: str,
    *,
    allow_private: Optional[bool] = None,
    resolve_dns: bool = True,
) -> str:
    """Validate ``url`` for server-side fetching and return it unchanged.

    Raises :class:`BlockedURLError` for unsupported schemes, credentials in the
    URL, blocked hostnames, and resolved addresses in non-public ranges.
    """
    if not isinstance(url, str) or not url.strip():
        raise BlockedURLError("URL must be a non-empty string.")
    url = url.strip()
    if len(url) > _MAX_URL_LENGTH:
        raise BlockedURLError("URL is too long.")
    if any(character in url for character in ("\n", "\r", "\x00")):
        raise BlockedURLError("URL contains control characters.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise BlockedURLError("Only http:// and https:// URLs may be fetched.")
    if parsed.username or parsed.password:
        raise BlockedURLError("URLs with embedded credentials are not allowed.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise BlockedURLError("URL is missing a hostname.")
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise BlockedURLError("URL has an invalid port.") from exc

    permitted_private = settings.allow_private_url_fetch if allow_private is None else allow_private
    if permitted_private:
        return url

    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(".localhost"):
        raise BlockedURLError(f"Host '{hostname}' is not a public address.")

    # A literal IP is checked directly; a name is resolved and every address
    # must be public (defeats DNS-rebinding to an internal range).
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        if _is_blocked_ip(literal):
            raise BlockedURLError(f"Address '{hostname}' is not a public address.")
        return url

    if resolve_dns:
        for resolved in _resolve_host(hostname, port):
            try:
                address = ipaddress.ip_address(resolved)
            except ValueError:
                continue
            if _is_blocked_ip(address):
                raise BlockedURLError(
                    f"Host '{hostname}' resolves to a non-public address ({resolved})."
                )
    return url


async def safe_fetch(
    url: str,
    *,
    timeout: Optional[float] = None,
    max_bytes: Optional[int] = None,
    max_redirects: Optional[int] = None,
    headers: Optional[dict[str, str]] = None,
) -> FetchResult:
    """Fetch ``url`` with per-hop SSRF validation and a hard size cap."""
    timeout = settings.url_fetch_timeout_seconds if timeout is None else timeout
    max_bytes = settings.url_fetch_max_bytes if max_bytes is None else max_bytes
    max_redirects = settings.url_fetch_max_redirects if max_redirects is None else max_redirects

    current = validate_outbound_url(url)
    request_headers = {"User-Agent": "AgenticRecommender/1.0 (+https)"}
    if headers:
        request_headers.update(headers)

    hops = 0
    async with httpx.AsyncClient(follow_redirects=False, timeout=timeout) as client:
        while True:
            # Disable automatic redirects: each Location is validated below.
            async with client.stream("GET", current, headers=request_headers) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise BlockedURLError("Redirect response without a Location header.")
                    hops += 1
                    if hops > max_redirects:
                        raise BlockedURLError("Too many redirects.")
                    current = validate_outbound_url(str(response.url.join(location)))
                    continue

                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise BlockedURLError(
                            f"Response exceeds the {max_bytes} byte fetch limit."
                        )
                    chunks.append(chunk)

                content_type = response.headers.get("content-type", "")
                encoding = response.encoding or "utf-8"
                body = b"".join(chunks)
                try:
                    text = body.decode(encoding, errors="replace")
                except LookupError:
                    text = body.decode("utf-8", errors="replace")
                return FetchResult(
                    url=url,
                    final_url=str(response.url),
                    status_code=response.status_code,
                    text=text,
                    content_type=content_type,
                )
