"""Sites from the addon folder, and the browser service they can use."""

import io
import json
import os
import subprocess
import sys
import urllib.error

import pytest

from aniworld_plus import addons, browser_service, providers
from aniworld_plus.web.media import SITE_KEYS

GOOD = """
import re
from aniworld_plus.providers import Provider

class Film:
    pass

def register(api):
    api.add_site(
        "demo", "Demo <b>",
        Provider(name="Demo", episode_pattern=re.compile(r"https://demo\\.test/f/\\w+"),
                 episode_cls=Film),
        lambda word: [{"title": word, "url": "https://demo.test/f/a", "poster_url": "p"}],
        genres=lambda: [{"name": "G", "slug": "g"}],
        genre_search=lambda slug, limit: [{"title": slug, "url": "https://demo.test/f/b"}],
    )
"""
STEALS = GOOD.replace('"demo", ', '"aniworld", ')
CHECK = """
import json
from aniworld_plus.web import media, settings_store, sitesearch
from aniworld_plus.web.app import create_app
from aniworld_plus.providers import resolve_provider
app = create_app()
app.config["TESTING"] = True
web = app.test_client()
print("RESULT" + json.dumps({
    "keys": [k for k in media.SITE_KEYS if k not in %r],
    "order": media.SITE_ORDER[-1],
    "search": sitesearch.search("demo", "x"),
    "genres": sitesearch.genres("demo"),
    "genre": sitesearch.genre_results("demo", "g", 5),
    "provider": resolve_provider("https://demo.test/f/a").name,
    "url": settings_store.url_enabled("https://demo.test/f/a"),
    "home": 'data-site="demo"' in web.get("/").text and "Demo <b>" not in web.get("/").text,
    "settings": 'data-setting="enable_demo"' in web.get("/settings").text,
}))
"""


def test_an_addon_site_shows_up_everywhere(tmp_path):
    folder = tmp_path / "addons"
    folder.mkdir()
    (folder / "a_broken.py").write_text("raise RuntimeError('boom')")
    (folder / "b_steals.py").write_text(STEALS)
    (folder / "c_demo.py").write_text(GOOD)
    (folder / "_skipped.py").write_text("raise SystemExit(3)")
    run = subprocess.run(
        [sys.executable, "-c", CHECK % (SITE_KEYS,)],
        env={**os.environ, "HOME": str(tmp_path), "ANIWORLD_ADDONS_DIR": str(folder)},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert "RESULT" in run.stdout, run.stderr[-2000:]
    got = json.loads(run.stdout.split("RESULT")[1])
    hit = {"title": "x", "url": "https://demo.test/f/a", "poster": "p"}
    assert got["keys"] == ["demo"]
    assert got["order"] == "demo"
    assert got["search"] == [hit]
    assert got["genres"] == [{"name": "G", "slug": "g"}]
    assert got["genre"][0][0]["title"] == "g"
    assert got["provider"] == "Demo"
    assert got["url"] and got["home"] and got["settings"]


def test_nothing_is_loaded_without_a_folder(monkeypatch):
    monkeypatch.delenv("ANIWORLD_ADDONS_DIR", raising=False)
    addons.load([], [])
    assert addons.sites() == {}
    assert set(providers.BUILTIN_SITE_KEYS) == set(SITE_KEYS)


@pytest.fixture
def service(monkeypatch):
    seen = []
    answer = {"code": 200, "results": []}

    def urlopen(request, timeout):
        seen.append(
            (request.selector, request.get_header("Authorization"), request.data)
        )
        if answer["code"] == 0:
            raise urllib.error.URLError("abc refused")
        if answer["code"] != 200:
            raise urllib.error.HTTPError(request.full_url, answer["code"], "", {}, None)
        return io.BytesIO(json.dumps({"results": answer["results"]}).encode())

    monkeypatch.setattr(browser_service.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("ANIWORLD_BROWSER_URL", "http://crawl.test:11235/")
    monkeypatch.setenv("ANIWORLD_BROWSER_TOKEN", "abc")
    return answer, seen


def _page(url, html="<p>hi</p>", status=200):
    return {"url": url, "status_code": status, "success": True, "html": html}


def test_pages_come_back_in_order_with_their_links(service):
    answer, seen = service
    html = (
        '<a href="/f/a?x=1&amp;y=2#top">A</a><a class="b" href=\'/f/a?x=1&y=2\'>A</a>'
        '<a href="mailto:a@b.c">M</a><a href="https://o.test/">O</a>'
    )
    answer["results"] = [_page("https://b.test/"), _page("https://a.test/", html)]
    first, second = browser_service.fetch(["https://a.test/", "https://b.test/"])
    assert (first.url, second.url) == ("https://a.test/", "https://b.test/")
    assert first.links() == ["https://a.test/f/a?x=1&y=2", "https://o.test/"]
    assert first.links(r"/f/") == ["https://a.test/f/a?x=1&y=2"]
    assert seen[0][:2] == ("/crawl", "Bearer abc")


@pytest.mark.parametrize(
    "page",
    [
        _page("https://a.test/", status=403),
        _page("https://a.test/", status=429),
        _page("https://a.test/", "<title>Just a moment...</title>"),
    ],
)
def test_a_site_that_says_no_is_left_alone(service, page):
    answer, seen = service
    answer["results"] = [page]
    with pytest.raises(browser_service.BrowserBlocked):
        browser_service.fetch("https://a.test/")
    assert len(seen) == 1


def test_errors_name_no_secret(service, monkeypatch):
    answer, _ = service
    answer["code"] = 401
    with pytest.raises(browser_service.BrowserServiceError, match="token is wrong"):
        browser_service.fetch("https://a.test/")
    answer["code"] = 200
    with pytest.raises(browser_service.BrowserServiceError, match="left out"):
        browser_service.fetch("https://a.test/")
    answer["code"] = 0
    with pytest.raises(browser_service.BrowserServiceError) as caught:
        browser_service.fetch("https://a.test/")
    assert "abc" not in str(caught.value)
    monkeypatch.delenv("ANIWORLD_BROWSER_URL")
    assert not browser_service.configured()
