"""Reject requests whose Host header names a foreign domain.

Without a login, DNS rebinding would let a foreign website resolve its own
name to this server and talk to it as if it were the same origin. Browsers
always send the name they resolved in the Host header, so only names that
can plausibly point at this server are accepted:

* IP literals (IPv4 and IPv6, any port) and ``localhost``
* single-label names (``nas``, ``aniworld``)
* names under the private-use suffixes ``.lan``, ``.local``, ``.home.arpa``
  and ``.internal``
* the host of ``ANIWORLD_WEB_BASE_URL``
* the entries of ``ANIWORLD_WEB_ALLOWED_HOSTS`` (comma separated, a leading
  ``*.`` matches any subdomain, a lone ``*`` turns the check off)
"""

import ipaddress
import os
from urllib.parse import urlparse

PRIVATE_SUFFIXES = (".lan", ".local", ".home.arpa", ".internal")


def _split_host(value):
    """Host name without port, lowercased and without a trailing dot."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return None
        return value[1:end]
    if value.count(":") > 1:
        # A bare IPv6 address without brackets
        return value
    host = value.rsplit(":", 1)[0] if ":" in value else value
    return host.rstrip(".")


def _is_ip(host):
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    return True


def _configured_hosts():
    entries = [
        e.strip().lower().rstrip(".")
        for e in os.environ.get("ANIWORLD_WEB_ALLOWED_HOSTS", "").split(",")
    ]
    base_url = os.environ.get("ANIWORLD_WEB_BASE_URL", "").strip()
    if base_url:
        parsed = urlparse(base_url if "//" in base_url else "//" + base_url)
        if parsed.hostname:
            entries.append(parsed.hostname.lower().rstrip("."))
    return [e for e in entries if e]


def host_allowed(header):
    """Whether a Host header value may reach the app."""
    configured = _configured_hosts()
    if "*" in configured:
        return True
    host = _split_host(header)
    if not host:
        return False
    if _is_ip(host) or host == "localhost":
        return True
    if any(ch in host for ch in "/\\@ \t") or ".." in host:
        return False
    if "." not in host:
        return True
    if host.endswith(PRIVATE_SUFFIXES):
        return True
    for entry in configured:
        if entry.startswith("*."):
            if host.endswith(entry[1:]) or host == entry[2:]:
                return True
        elif host == entry:
            return True
    return False


def wrap(wsgi_app):
    """WSGI middleware answering 421 Misdirected Request for foreign hosts.

    It has to sit outside any middleware that rewrites HTTP_HOST so it sees
    the name the browser actually used.
    """

    def middleware(environ, start_response):
        header = environ.get("HTTP_HOST")
        if header is None:
            # HTTP/1.0 without Host: not something a browser does
            return wsgi_app(environ, start_response)
        if host_allowed(header):
            return wsgi_app(environ, start_response)
        body = (
            b"Misdirected Request: this host name is not allowed. "
            b"Add it to ANIWORLD_WEB_ALLOWED_HOSTS.\n"
        )
        start_response(
            "421 Misdirected Request",
            [
                ("Content-Type", "text/plain; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ],
        )
        return [body]

    return middleware
