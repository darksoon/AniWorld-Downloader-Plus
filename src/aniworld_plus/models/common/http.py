"""Thin HTTP helpers shared by the scraping models.

They wrap the project's GLOBAL_SESSION so every site model fetches pages with
the same browser-like headers and DoH resolver, and adds an opt-in captcha
check that raises a readable error instead of silently parsing a challenge
page.
"""

import ipaddress
import os
import re
import socket
import threading
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import getproxies

import niquests
from niquests.packages.urllib3 import ResolverDescription

try:
    from ...config import GLOBAL_SESSION, new_http_session
except ImportError:
    from aniworld_plus.config import GLOBAL_SESSION, new_http_session

_CHALLENGE_STATUSES = (403, 429, 503)
_CAPTCHA_HINTS = (
    "cf-challenge",
    "captcha",
    "just a moment",
    "verifizierung",
    "verification required",
    "attention required",
)
PLAYER_ACCOUNT_SETTINGS = {
    "aniworld.to": "ANIWORLD_ANIWORLD_REMEMBER_TOKEN",
    "serienstream.to": "ANIWORLD_SERIENSTREAM_REMEMBER_TOKEN",
}


# host -> {"count", "first", "last"} (epoch seconds) of saved logins that no
# longer led to a hoster. The download falls back to the normal route, so
# nothing fails; the web UI reads this to tell the user to renew the token.
_saved_login_fallbacks = {}
_saved_login_ok = {}  # host -> when the saved login last gave a hoster
_saved_login_lock = threading.Lock()


def _record_saved_login_fallback(host):
    now = time.time()
    with _saved_login_lock:
        entry = _saved_login_fallbacks.setdefault(
            host, {"count": 0, "first": now, "last": now}
        )
        entry["count"] += 1
        entry["last"] = now


def saved_login_fallbacks():
    """A copy of the saved-login fallbacks seen since the process started."""
    with _saved_login_lock:
        return {
            host: {**entry, "ok": _saved_login_ok.get(host)}
            for host, entry in _saved_login_fallbacks.items()
        }


def _login_worked_lately(host):
    """A login that gave hosters today is fine: the site only hands out so many
    in a row and wants a captcha for the next one."""
    with _saved_login_lock:
        worked = _saved_login_ok.get(host)
    return worked is not None and time.time() - worked < 86400


class CaptchaRequired(RuntimeError):
    """Raised when a page looks like a Cloudflare / captcha challenge."""


class PlayerLinkGone(RuntimeError):
    """The site's own player endpoint returned HTTP 410."""


class PlayerVerificationTimeout(TimeoutError):
    """The user did not complete verification within the manual wait."""

    # Only this hoster asked for it, another one may do without
    hoster_only = False


class CaptchaAhead(PlayerVerificationTimeout):
    """The next step would open a captcha, and the caller asked not to."""


def raise_for_hoster_status(response):
    """Raise for a hoster's HTTP error, except its Cloudflare bot challenge.

    Callers only need the hoster's URL. A challenge (e.g. Doodstream's 403 to
    this session) says nothing about the video, and the extractor fetches the
    page itself with a client the hoster accepts.
    """
    if (
        getattr(response, "status_code", None) in _CHALLENGE_STATUSES
        and response.headers.get("cf-mitigated") == "challenge"
    ):
        return
    response.raise_for_status()


def raise_for_gone_player_link(response, requested_url):
    """Distinguish a gone first-party player link from a hoster's HTTP error."""
    if getattr(response, "status_code", None) != 410:
        return
    requested = urlsplit(requested_url)
    final = urlsplit(response.url or requested_url)
    if requested.path == final.path == "/r" and requested.hostname == final.hostname:
        raise PlayerLinkGone("The site's player link is no longer available (HTTP 410)")


def _is_external_hoster(url, site_hosts):
    target = urlsplit(url)
    return (
        target.scheme in {"http", "https"}
        and target.hostname is not None
        and target.hostname.removeprefix("www.") not in site_hosts
    )


def get_saved_login_player(redirect_url, *, host, site_hosts, hoster_timeout=15):
    """Fetch the player using a cookie scoped to the first-party HTTPS request."""
    setting = PLAYER_ACCOUNT_SETTINGS[host]
    token = os.getenv(setting, "").strip()
    if not token:
        return None
    parsed = urlsplit(redirect_url)
    if (parsed.scheme, parsed.netloc, parsed.path) != ("https", host, "/r"):
        return None
    if not re.fullmatch(r"[A-Za-z0-9._~+/%=\-]+", token):
        raise ValueError(f"{setting} must contain only the cookie value")

    # Keep account state out of the shared session and out of redirects.
    with new_http_session(GLOBAL_SESSION.headers) as session:
        response = session.get(
            redirect_url,
            headers={"Cookie": f"remember_token={token}"},
            timeout=15,
            allow_redirects=False,
        )
    raise_for_gone_player_link(response, redirect_url)
    response.raise_for_status()
    location = response.headers.get("Location") if response.is_redirect else None
    if location:
        hoster_url = urljoin(redirect_url, location)
        if _is_external_hoster(hoster_url, site_hosts):
            response = GLOBAL_SESSION.get(hoster_url, timeout=hoster_timeout)
            # A redirect back to the site can still need player verification.
            if _is_external_hoster(str(response.url or ""), site_hosts):
                raise_for_hoster_status(response)
            else:
                response.raise_for_status()
            with _saved_login_lock:
                _saved_login_ok[host] = time.time()
            return response
    _record_saved_login_fallback(host)
    if _login_worked_lately(host):
        raise CaptchaRequired(f"{host} gives no more hosters for now")
    raise CaptchaRequired(
        f"{host} did not return a hoster for the saved login. "
        f"Sign in again and update {setting}."
    )


_CARRIES_IPV4 = tuple(map(ipaddress.ip_network, ("64:ff9b::/96", "2002::/16")))


def public_addresses(host):
    """The host's addresses (looked up once via DoH), none if one is internal."""
    infos = GLOBAL_SESSION.resolver.getaddrinfo(
        host, None, socket.AF_UNSPEC, socket.SOCK_STREAM
    )
    addresses = []
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        ip = getattr(address, "ipv4_mapped", None) or address
        # NAT64 and 6to4 carry an IPv4 address inside, which may be internal
        if any(ip in net for net in _CARRIES_IPV4 if net.version == ip.version):
            return []
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or getattr(ip, "is_site_local", False)
        ):
            return []
        addresses.append(str(address))
    return addresses


def _pinned_session(host, addresses):
    """A session that connects to the checked addresses only.

    The system's own lookup could give another answer. With a proxy set it is
    the proxy that looks the name up.
    """
    if getproxies():
        return niquests.Session()
    resolver = ResolverDescription.from_url("in-memory://default").new()
    for address in addresses:
        resolver.register(host, address)
    return niquests.Session(resolver=resolver)


def get_public(url, *, timeout=30, cookies=None, hops=5):
    """GET a page of a site whose domain is not fixed.

    Anybody can register a fitting name and point or redirect it to a service
    in the own network, so every address on the way has to be a public one.
    """
    for _ in range(hops):
        target = urlsplit(url)
        if target.scheme not in {"http", "https"} or not target.hostname:
            break
        addresses = public_addresses(target.hostname)
        if not addresses:
            break
        with _pinned_session(target.hostname, addresses) as session:
            response = session.get(
                url, timeout=timeout, cookies=cookies, allow_redirects=False
            )
        location = response.headers.get("Location") if response.is_redirect else None
        if not location:
            return response
        url = urljoin(url, location)
    raise ValueError("The address does not lead to a public website")


def get_session():
    """Return the shared HTTP session."""
    return GLOBAL_SESSION


def is_captcha_page(html, status_code=200):
    if status_code in _CHALLENGE_STATUSES:
        return True
    lowered = (html or "")[:4000].lower()
    return any(hint in lowered for hint in _CAPTCHA_HINTS)


def get_html(url, headers=None, timeout=20, check_captcha=True):
    """GET a URL and return its text, raising CaptchaRequired on a challenge.

    Forces gzip/deflate so responses are always decodable: several of the
    German mirror sites serve Brotli, which niquests can only decode when the
    optional brotli package is present. Without it the body comes back as
    undecoded bytes and every parser silently finds nothing.
    """
    request_headers = {"Accept-Encoding": "gzip, deflate"}
    if headers:
        request_headers.update(headers)
    resp = GLOBAL_SESSION.get(url, headers=request_headers, timeout=timeout)
    # The status alone is no proof: a 429 has to stay a throttle error
    if check_captcha and resp.status_code >= 400 and is_captcha_page(resp.text):
        raise CaptchaRequired(f"captcha / challenge page for {url}")
    resp.raise_for_status()
    text = resp.text
    if check_captcha and is_captcha_page(text, resp.status_code):
        raise CaptchaRequired(f"captcha / challenge page for {url}")
    return text
