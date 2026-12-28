"""Sites from the addon folder, and the browser service they can use."""

import io
import json
import os
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

from aniworld_plus import addons, browser_service, providers
from aniworld_plus.addon_film import FilmPage
from aniworld_plus.web.media import SITE_KEYS

ADDONS = Path(__file__).resolve().parents[1] / "addons"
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


FILM_HTML = """<html><head><meta property="og:image" content="/p.jpg">
<meta content="Ein Film." property="og:description"></head><body>
<h1>Der <b>Test</b> &amp; Co (2021)</h1><a href="https://example.org/voe-news">x</a>
<iframe src="//voe.sx/e/abc"></iframe><li data-link="https://vidoza.net/embed-1.html">
<a href="https://voe.sx/">home</a></body></html>"""
SEARCH_HTML = """<a href="/film/test-co"><img data-src="/p.jpg" alt="bild"></a>
<a href="/film/test-co">Der Test &amp; Co</a><a href="/film/test-co/kommentare">no</a>
<a href="/film/zwei" title="Zwei"></a><a href="/about">no</a>"""
FILMS = """
import json, shutil, sys
from pathlib import Path
from aniworld_plus import browser_service, providers
from aniworld_plus.web import sitesearch
from aniworld_plus.web.app import create_app
film, found = sys.argv[1:3]
opened = []
def fetch(url, *, wait_for=None):
    opened.append(url)
    return [browser_service.Page(url, 200, found if "?s=" in url else film)]
browser_service.fetch = fetch
app = create_app()
app.config["TESTING"] = True
web = app.test_client()
url = "https://example.org/film/test-co"
item = providers.resolve_provider(url).episode_cls(url=url, selected_path="/x")
other = providers.resolve_provider(url).episode_cls(url=url, selected_language="English Dub")
print("RESULT" + json.dumps({
    "search": sitesearch.search("example", "der test"),
    "opened": opened[0],
    "file": str(item._episode_path.relative_to("/x").name),
    "hosters": item.hosters,
    "link": item.provider_url,
    "other": other.available_providers(),
    "series": web.get("/api/series?url=" + url).json,
    "seasons": web.get("/api/seasons?url=" + url).json,
    "episodes": web.get("/api/episodes?url=" + url).json,
    "providers": web.get("/api/providers?url=" + url).json,
}))
"""


def test_the_crawl4ai_addon_searches_and_opens_films(tmp_path):
    folder = tmp_path / "addons"
    shutil.copytree(ADDONS, folder)
    run = subprocess.run(
        [sys.executable, "-c", FILMS, FILM_HTML, SEARCH_HTML],
        env={
            **os.environ,
            "HOME": str(tmp_path),
            "ANIWORLD_ADDONS_DIR": str(folder),
            "ANIWORLD_PROVIDER": "VOE",
        },
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert "RESULT" in run.stdout, run.stderr[-2000:]
    got = json.loads(run.stdout.split("RESULT")[1])
    assert got["opened"] == "https://example.org/?s=der+test"
    assert got["search"] == [
        {
            "title": "Der Test & Co",
            "url": "https://example.org/film/test-co",
            "poster": "https://example.org/p.jpg",
        },
        {"title": "Zwei", "url": "https://example.org/film/zwei", "poster": ""},
    ]
    assert got["file"].startswith("Der Test & Co (2021).")
    assert got["hosters"] == {
        "VOE": "https://voe.sx/e/abc",
        "Vidoza": "https://vidoza.net/embed-1.html",
    }
    assert got["link"] == "https://voe.sx/e/abc"
    assert got["other"] == []
    assert got["series"]["title"] == "Der Test & Co"
    assert got["seasons"]["seasons"][0]["are_movies"] is True
    assert got["episodes"]["episodes"][0]["available_languages"] == ["German Dub"]
    assert set(got["providers"]["providers"]["German Dub"]) == {"VOE", "Vidoza"}


def test_the_template_is_a_working_addon(tmp_path, monkeypatch):
    shutil.copy(ADDONS / "_template.py", tmp_path / "mine.py")
    monkeypatch.setenv("ANIWORLD_ADDONS_DIR", str(tmp_path))
    try:
        addons.load(providers.BUILTIN_SITE_KEYS, ["VOE"])
        site = addons.sites()["example"]
        module = sys.modules["aniworld_plus_addon_mine"]
        monkeypatch.setattr(module, "get_html", lambda url: SEARCH_HTML)
        assert site.films
        assert [hit["title"] for hit in site.search("x")][:1] == ["Der Test & Co"]
    finally:
        monkeypatch.delenv("ANIWORLD_ADDONS_DIR")
        addons.load([], [])


@pytest.mark.parametrize(
    ("html", "title"),
    [
        ('<title>Site</title><em itemprop="name">Ein <i>Film</i></em>', "Ein Film"),
        ("<title>Ein Film (2020) - Example.org</title>", "Ein Film"),
        ("<h1> </h1><title>Ein Film</title>", "Ein Film"),
    ],
)
def test_the_title_is_found_without_a_heading(html, title, monkeypatch):
    monkeypatch.setattr(FilmPage, "load", lambda self: html)
    assert FilmPage("https://example.org/film/a").title == title


@pytest.mark.parametrize(
    ("html", "year"),
    [
        ("<h1>A (1999)</h1><p>Jahr: 2026</p>", 1999),
        ("<h1>A</h1><p>Jahr: <b>2026</b></p>", None),
        ("<h1>A</h1>Ver&ouml;ffentlicht: 1999", 1999),
        ('<h1>A</h1><meta itemprop="datePublished" content="1999-03-31">', 1999),
        ('<h1>A</h1>{"datePublished":"1999-03-31"}', 1999),
        ("<h1>A</h1>Veröffentlicht: 31.03.1999", 1999),
        ("<h1>A</h1>Veröffentlicht: 1999 Veröffentlicht: 2026", None),
    ],
)
def test_no_year_is_better_than_a_wrong_one(html, year, monkeypatch):
    monkeypatch.setattr(FilmPage, "load", lambda self: html)
    assert FilmPage("https://example.org/film/a").release_year == year
