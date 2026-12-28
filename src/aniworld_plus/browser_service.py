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
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin

_MAX_ANSWER = 64 * 1024 * 1024
_MAX_PAGES = 20


class BrowserServiceError(RuntimeError):
    """The service is missing, unreachable or answered with nonsense."""


class BrowserBlocked(BrowserServiceError):
    """The site does not let the browser in."""


class _Links(HTMLParser):
    """Collects (href, [possible titles], picture text, picture) of every link."""

    def __init__(self):
        super().__init__()
        self.links = []
        self._open = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.handle_endtag("a")
            self._open = [attrs.get("href"), attrs.get("title"), "", None, None]
        elif tag == "img" and self._open:
            self._open[3] = self._open[3] or attrs.get("alt")
            self._open[4] = self._open[4] or attrs.get("data-src") or attrs.get("src")

    def handle_data(self, data):
        if self._open:
            self._open[2] += data

    def handle_endtag(self, tag):
        if tag == "a" and self._open:
            href, title, text, alt, image = self._open
            self._open = None
            if href:
                self.links.append((href, [title, text], alt, image))


class _Attributes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = []

    def handle_starttag(self, tag, attrs):
        self.values += [value.strip() for _, value in attrs if value]


def attributes(html):
    """Every attribute value of a page; hosters hide in href, src and data-*."""
    parser = _Attributes()
    parser.feed(html)
    return parser.values


@dataclass(frozen=True)
class Page:
    url: str
    status: int
    html: str

    def cards(self, pattern=None):
        """The links as [{"url", "title", "poster_url"}], once each and in order.

        Several links to one page (a picture and a heading) become one card.
        """
        parser = _Links()
        parser.feed(self.html)
        found = {}
        pictures = {}
        for href, titles, alt, image in parser.links:
            url = urldefrag(urljoin(self.url, href.strip())).url
            if not url.startswith(("http://", "https://")) or (
                pattern is not None and not re.search(pattern, url)
            ):
                continue
            card = found.setdefault(url, {"url": url, "title": "", "poster_url": ""})
            title = next((" ".join(t.split()) for t in titles if t and t.strip()), "")
            card["title"] = card["title"] or title
            pictures[url] = pictures.get(url) or alt
            if image and not card["poster_url"]:
                card["poster_url"] = urljoin(self.url, image)
        for url, card in found.items():  # the text of a picture is the last resort
            card["title"] = card["title"] or " ".join((pictures[url] or "").split())
        return list(found.values())

    def links(self, pattern=None):
        """The absolute links of the page, once each and in order."""
        return [card["url"] for card in self.cards(pattern)]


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
