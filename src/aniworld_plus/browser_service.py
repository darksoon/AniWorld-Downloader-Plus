"""Fetch pages through a crawl4ai service, for sites that need JavaScript.

Meant for addons. The service opens the page as an ordinary browser. When a
site answers with a challenge or refuses, BrowserBlocked is raised and nothing
is tried again: this is no way around a site's protection.
"""

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from html import unescape
from urllib.parse import urldefrag, urljoin

_MAX_ANSWER = 64 * 1024 * 1024
_MAX_PAGES = 20
_HREF = re.compile(r"""<a\b[^>]*?\bhref\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


class BrowserServiceError(RuntimeError):
    """The service is missing, unreachable or answered with nonsense."""


class BrowserBlocked(BrowserServiceError):
    """The site does not let the browser in."""


@dataclass(frozen=True)
class Page:
    url: str
    status: int
    html: str

    def links(self, pattern=None):
        """The absolute links of the page, once each and in order."""
        found = {}
        for href in _HREF.findall(self.html):
            url = urldefrag(urljoin(self.url, unescape(href.strip()))).url
            if url.startswith(("http://", "https://")) and (
                pattern is None or re.search(pattern, url)
            ):
                found[url] = None
        return list(found)


def configured():
    return bool(os.environ.get("ANIWORLD_BROWSER_URL", "").strip())


def _call(path, payload, timeout):
    base = os.environ.get("ANIWORLD_BROWSER_URL", "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise BrowserServiceError("ANIWORLD_BROWSER_URL is not set up")
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("ANIWORLD_BROWSER_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        base + path, data=json.dumps(payload).encode(), headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            data = json.loads(answer.read(_MAX_ANSWER))
    except urllib.error.HTTPError as exc:
        reason = "the token is wrong" if exc.code in (401, 403) else f"HTTP {exc.code}"
        raise BrowserServiceError(f"Browser service: {reason}") from None
    except (OSError, ValueError) as exc:
        raise BrowserServiceError(
            f"Browser service did not answer ({type(exc).__name__})"
        ) from None
    if not isinstance(data, dict):
        raise BrowserServiceError("Browser service sent an unknown answer")
    return data


def fetch(urls, *, wait_for=None, timeout=60):
    """Open one URL or up to 20 at once; returns the pages in the same order.

    wait_for: a CSS selector that has to show up before the page is read.
    """
    from .playwright.captcha import is_captcha_page

    urls = [urls] if isinstance(urls, str) else list(urls)
    if not urls:
        return []
    if len(urls) > _MAX_PAGES:
        raise ValueError(f"At most {_MAX_PAGES} pages at once")
    options = {"cache_mode": "bypass", "page_timeout": int(timeout * 500)}
    if wait_for:
        options["wait_for"] = f"css:{wait_for}"
    data = _call(
        "/crawl",
        {
            "urls": urls,
            "browser_config": {"type": "BrowserConfig", "params": {"headless": True}},
            "crawler_config": {"type": "CrawlerRunConfig", "params": options},
        },
        timeout,
    )
    results = {
        item.get("url"): item
        for item in data.get("results") or []
        if isinstance(item, dict)
    }
    pages = []
    for url in urls:
        item = results.get(url)
        if item is None:
            raise BrowserServiceError("Browser service left out a page")
        status, html = item.get("status_code") or 0, item.get("html") or ""
        if status == 429 or is_captcha_page(html, status):
            raise BrowserBlocked("The site does not let the browser in")
        if not item.get("success") or status >= 400:
            raise BrowserServiceError(f"The page could not be opened (HTTP {status})")
        pages.append(Page(url, status, html))
    return pages
