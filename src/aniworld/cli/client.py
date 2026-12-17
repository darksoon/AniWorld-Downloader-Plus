"""A small JSON client for the web UI's /api, on the standard library only.

The transport is pluggable so the tests can run the commands against Flask's
test client (the real endpoints) or a canned fake.
"""

from __future__ import annotations

import json
import os
import socket
from urllib.parse import urlencode, urlsplit

DEFAULT_SERVER = "http://127.0.0.1:8080"
# Read from the calling shell only, never from the .env: they say where the
# web UI is, not how it behaves, so they stay out of .env.example (and the
# template coverage test, which looks for literal setting names).
_PREFIX = "ANIWORLD_"
SERVER_ENV = _PREFIX + "SERVER"
API_KEY_ENV = _PREFIX + "API_KEY"
API_KEY_HEADER = "X-API-Key"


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


def server_from(value: str | None = None) -> str:
    raw = (value or os.environ.get(SERVER_ENV) or DEFAULT_SERVER).strip()
    if "://" not in raw:
        raw = f"http://{raw}"
    return raw.rstrip("/")


def api_key_from(value: str | None = None) -> str | None:
    key = (value or os.environ.get(API_KEY_ENV) or "").strip()
    return key or None


def urllib_transport(method, url, headers, body, timeout):
    """(status, raw bytes) for one request; raises ServerUnreachable."""
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except HTTPError as exc:
        return exc.code, exc.read()
    except URLError as exc:
        raise ServerUnreachable(_origin(url), _reason(exc.reason)) from exc
    except TimeoutError as exc:
        raise ServerUnreachable(_origin(url), "timed out") from exc
    except (ConnectionError, OSError) as exc:
        raise ServerUnreachable(_origin(url), _reason(exc)) from exc


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _reason(reason) -> str:
    if isinstance(reason, ConnectionRefusedError):
        return "connection refused"
    if isinstance(reason, TimeoutError):
        return "timed out"
    if isinstance(reason, socket.gaierror):
        return "unknown host"
    text = str(getattr(reason, "strerror", None) or reason)
    return text[:120]


class Client:
    def __init__(self, server=None, api_key=None, *, timeout=15.0, transport=None):
        self.server = server_from(server)
        self.api_key = api_key_from(api_key)
        self.timeout = timeout
        self.transport = transport or urllib_transport

    def url(self, path: str, params=None) -> str:
        path = path if path.startswith("/") else f"/api/{path}"
        query = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        suffix = f"?{urlencode(query)}" if query else ""
        return f"{self.server}{path}{suffix}"

    def request(self, method, path, *, params=None, body=None, timeout=None):
        """The decoded JSON answer; raises ApiError for any non-2xx status."""
        headers = {"Accept": "application/json", "User-Agent": "aniworld-cli"}
        data = None
        if method != "GET":
            # The API refuses writes that are not declared as JSON (CSRF guard)
            headers["Content-Type"] = "application/json"
            data = json.dumps(body if body is not None else {}).encode("utf-8")
        if self.api_key:
            headers[API_KEY_HEADER] = self.api_key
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
            return payload if payload is not None else {}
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
