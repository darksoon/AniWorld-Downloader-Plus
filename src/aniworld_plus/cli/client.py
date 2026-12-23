"""A small JSON client for the web UI's /api, on the standard library only.

The transport is pluggable so the tests can run the commands against Flask's
test client (the real endpoints) or a canned fake.
"""

from __future__ import annotations

import base64
import functools
import http.client
import ipaddress
import json
import os
import socket
from urllib.parse import unquote, urlencode, urlsplit, urlunsplit

DEFAULT_SERVER = "http://127.0.0.1:8080"
# Where the commands find the web UI: --server, the calling shell, the .env in
# the config folder, then the local default. Empty values mean "not set".
SERVER_ENV = "ANIWORLD_SERVER"
API_KEY_ENV = "ANIWORLD_API_KEY"
API_KEY_HEADER = "X-API-Key"
AUTH_HEADERS = (API_KEY_HEADER, "Authorization")


class ServerUnreachable(Exception):
    """The web UI did not answer at all."""

    def __init__(self, server: str, reason: str = ""):
        self.server = server
        self.reason = reason
        super().__init__(f"{server}: {reason}" if reason else server)


class ApiError(Exception):
    """The web UI answered with an error status."""

    def __init__(self, status: int, message: str, payload=None):
        self.status = status
        self.message = message
        self.payload = payload if isinstance(payload, dict) else {}
        super().__init__(f"HTTP {status}: {message}")


class InvalidServer(ValueError):
    """--server / ANIWORLD_SERVER is not a usable http(s) address."""


# ---------------------------------------------------------------------------
# Where server and key come from
# ---------------------------------------------------------------------------
def _env_file_values() -> dict:
    """The .env of the config folder, read without loading aniworld_plus.config."""
    try:
        from ..env import read_env_values, resolve_app_dir

        return read_env_values(resolve_app_dir() / ".env")
    except Exception:
        return {}


def resolve_setting(flag, name, default=None, env_file=None):
    """(value, source): flag > environment > .env > default.

    source is one of "flag", "environment", ".env" and "default". env_file is
    a callable returning the .env values, so the file is only read when needed.
    """
    if flag is not None and str(flag).strip():
        return str(flag).strip(), "flag"
    value = os.environ.get(name, "")
    if value.strip():
        return value.strip(), "environment"
    values = (env_file or _env_file_values)()
    value = str(values.get(name) or "")
    if value.strip():
        return value.strip(), ".env"
    return default, "default"


def resolve_connection(server=None, api_key=None):
    """{"server", "server_source", "api_key", "api_key_source"} for a client."""
    cache = {}

    def env_file():
        if "values" not in cache:
            cache["values"] = _env_file_values()
        return cache["values"]

    server_value, server_source = resolve_setting(
        server, SERVER_ENV, DEFAULT_SERVER, env_file
    )
    key_value, key_source = resolve_setting(api_key, API_KEY_ENV, None, env_file)
    return {
        "server": server_value,
        "server_source": server_source,
        "api_key": key_value,
        "api_key_source": key_source if key_value else "none",
    }


# ---------------------------------------------------------------------------
# Server addresses
# ---------------------------------------------------------------------------
def parse_server(value) -> tuple[str, str | None]:
    """(base URL without credentials, basic auth "user:password" or None).

    Raises InvalidServer with a one-line reason for anything that is not an
    http(s) address with a host and a numeric port.
    """
    raw = str(value or "").strip()
    if not raw:
        raw = DEFAULT_SERVER
    if "://" not in raw:
        raw = f"http://{raw}"
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise InvalidServer(f"not a valid address: {exc}") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise InvalidServer(f"use http:// or https://, not {parts.scheme}://")
    if not parts.hostname:
        raise InvalidServer("the address has no host name")
    try:
        port = parts.port
    except ValueError:
        raise InvalidServer("the port must be a number from 1 to 65535") from None
    if port == 0:
        raise InvalidServer("the port must be a number from 1 to 65535")
    if parts.query or parts.fragment:
        raise InvalidServer("the address cannot have a ?query or #fragment")
    host = parts.hostname
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    netloc = host if port is None else f"{host}:{port}"
    credentials = None
    if parts.username is not None:
        credentials = f"{unquote(parts.username)}:{unquote(parts.password or '')}"
    base = urlunsplit((scheme, netloc, parts.path.rstrip("/"), "", ""))
    return base, credentials


def server_from(value: str | None = None) -> str:
    """The base URL for --server / ANIWORLD_SERVER, without credentials."""
    raw = value if value is not None and str(value).strip() else None
    if raw is None:
        raw = os.environ.get(SERVER_ENV) or DEFAULT_SERVER
    return parse_server(raw)[0]


def api_key_from(value: str | None = None) -> str | None:
    key = (value or os.environ.get(API_KEY_ENV) or "").strip()
    return key or None


def redact(url: str) -> str:
    """The URL with any user:password@ removed, for messages."""
    try:
        parts = urlsplit(str(url))
    except ValueError:
        return str(url)
    if "@" not in parts.netloc:
        return str(url)
    netloc = parts.netloc.rsplit("@", 1)[1]
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------
def _origin(url: str) -> str:
    parts = urlsplit(url)
    netloc = parts.netloc.rsplit("@", 1)[-1]
    return f"{parts.scheme}://{netloc}"


def _same_origin(a: str, b: str) -> bool:
    first, second = urlsplit(a), urlsplit(b)
    try:
        return (
            first.scheme.lower(),
            (first.hostname or "").lower(),
            first.port or (443 if first.scheme == "https" else 80),
        ) == (
            second.scheme.lower(),
            (second.hostname or "").lower(),
            second.port or (443 if second.scheme == "https" else 80),
        )
    except ValueError:
        return False


@functools.lru_cache(maxsize=32)
def is_local_host(host: str | None) -> bool:
    """True for loopback, private and link-local addresses (and names of them)."""
    if not host:
        return False
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        addresses = [ipaddress.ip_address(host.split("%", 1)[0])]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except (OSError, UnicodeError):
            return False
        addresses = []
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(info[4][0].split("%", 1)[0]))
            except ValueError:
                continue
        if not addresses:
            return False
    return all(a.is_loopback or a.is_private or a.is_link_local for a in addresses)


class RedirectRefused(ApiError):
    """The server pointed somewhere else; the key is not sent there."""


def _redirect_handler():
    from urllib.request import HTTPRedirectHandler

    class SameOriginRedirects(HTTPRedirectHandler):
        """Follow redirects on the same origin only.

        urllib copies every request header to the new URL, the API key
        included, so a redirect to another host or scheme is refused.
        """

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not _same_origin(req.full_url, newurl):
                raise RedirectRefused(
                    code,
                    f"the server redirected to {_origin(redact(newurl))}, "
                    "not followed (the API key stays with "
                    f"{_origin(req.full_url)})",
                )
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return SameOriginRedirects()


def build_opener_for(url: str):
    """An opener without proxies for local addresses and with safe redirects."""
    from urllib.request import ProxyHandler, build_opener

    handlers = [_redirect_handler()]
    if is_local_host(urlsplit(url).hostname):
        handlers.append(ProxyHandler({}))
    return build_opener(*handlers)


def _tls_mismatch(reason) -> bool:
    import ssl

    if not isinstance(reason, ssl.SSLError):
        return False
    # OpenSSL words it either way: "RECORD_LAYER_FAILURE" or "record layer failure"
    text = str(reason).upper().replace(" ", "_")
    return any(
        mark in text
        for mark in ("WRONG_VERSION_NUMBER", "RECORD_LAYER_FAILURE", "HTTP_REQUEST")
    )


def urllib_transport(method, url, headers, body, timeout):
    """(status, raw bytes) for one request; raises ServerUnreachable."""
    from urllib.error import HTTPError, URLError
    from urllib.request import Request

    origin = _origin(url)
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with build_opener_for(url).open(request, timeout=timeout) as response:
            return response.status, response.read()
    except ApiError:
        raise
    except HTTPError as exc:
        return exc.code, exc.read()
    except URLError as exc:
        if _tls_mismatch(exc.reason):
            raise ServerUnreachable(
                origin, "TLS handshake failed, is it plain http://?"
            ) from exc
        if isinstance(exc.reason, TimeoutError):
            raise ServerUnreachable(origin, _timed_out(url)) from exc
        raise ServerUnreachable(origin, _reason(exc.reason)) from exc
    except TimeoutError as exc:
        raise ServerUnreachable(origin, _timed_out(url)) from exc
    except http.client.HTTPException as exc:
        raise ServerUnreachable(
            origin, f"not an HTTP answer ({type(exc).__name__})"
        ) from exc
    except (ConnectionError, OSError) as exc:
        raise ServerUnreachable(origin, _reason(exc)) from exc
    except ValueError as exc:
        raise ServerUnreachable(origin, _reason(exc)) from exc


def _timed_out(url) -> str:
    if urlsplit(url).scheme == "https":
        return "timed out (if the server speaks plain HTTP, use http://)"
    return "timed out"


def _reason(reason) -> str:
    if isinstance(reason, ConnectionRefusedError):
        return "connection refused"
    if isinstance(reason, TimeoutError):
        return "timed out"
    if isinstance(reason, socket.gaierror):
        return "unknown host"
    if _tls_mismatch(reason):
        return "TLS handshake failed, is it plain http://?"
    text = str(getattr(reason, "strerror", None) or reason)
    return redact(text.splitlines()[0] if text else "")[:120]


class Client:
    def __init__(self, server=None, api_key=None, *, timeout=15.0, transport=None):
        raw = server if server is not None and str(server).strip() else None
        if raw is None:
            raw = os.environ.get(SERVER_ENV) or DEFAULT_SERVER
        self.server, self.credentials = parse_server(raw)
        self.api_key = api_key_from(api_key)
        self.timeout = timeout
        self.transport = transport or urllib_transport

    def url(self, path: str, params=None) -> str:
        path = path if path.startswith("/") else f"/api/{path}"
        query = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        suffix = f"?{urlencode(query)}" if query else ""
        return f"{self.server}{path}{suffix}"

    def request(self, method, path, *, params=None, body=None, timeout=None):
        """The decoded JSON object; raises ApiError for any non-2xx status."""
        headers = {"Accept": "application/json", "User-Agent": "aniworld-cli"}
        data = None
        if method != "GET":
            # The API refuses writes that are not declared as JSON (CSRF guard)
            headers["Content-Type"] = "application/json"
            data = json.dumps(body if body is not None else {}).encode("utf-8")
        if self.api_key:
            headers[API_KEY_HEADER] = self.api_key
        if self.credentials:
            token = base64.b64encode(self.credentials.encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        status, raw = self.transport(
            method,
            self.url(path, params),
            headers,
            data,
            self.timeout if timeout is None else timeout,
        )
        payload = _decode(raw)
        if 200 <= status < 300:
            if payload is None and raw:
                raise ApiError(status, "the server did not answer with JSON")
            if payload is None:
                return {}
            if not isinstance(payload, dict):
                raise ApiError(status, "the server answered with something unexpected")
            return payload
        raise ApiError(status, _message(status, payload, raw), payload)

    def get(self, path, **params):
        timeout = params.pop("_timeout", None)
        return self.request("GET", path, params=params, timeout=timeout)

    def post(self, path, body=None, *, timeout=None):
        return self.request("POST", path, body=body, timeout=timeout)

    def delete(self, path, *, timeout=None):
        return self.request("DELETE", path, timeout=timeout)


def _decode(raw):
    if not raw:
        return None
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _message(status, payload, raw) -> str:
    if isinstance(payload, dict):
        for key in ("message", "error"):
            if isinstance(payload.get(key), str) and payload[key]:
                return payload[key]
    if status == 401:
        return "login required: pass --api-key or set ANIWORLD_API_KEY"
    if status == 403:
        return "not allowed: this needs an API key with admin scope"
    if status == 404:
        return "not found"
    return f"HTTP {status}"
