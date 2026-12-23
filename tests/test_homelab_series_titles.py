"""Episode titles for the series page, cached on disk per series."""

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from aniworld_plus.models import AniworldSeason
from aniworld_plus.models.s_to.season import SerienstreamSeason
from aniworld_plus.web import completeness

URL = "https://aniworld.to/anime/stream/example"
FIXTURE = Path(__file__).parent / "fixtures" / "aniworld_season_titles.html"


def fixture_season():
    season = AniworldSeason(f"{URL}/staffel-1")
    season._AniworldSeason__html = FIXTURE.read_text(encoding="utf-8")
    return season


@pytest.fixture(autouse=True)
def titles_dir(monkeypatch, tmp_path):
    folder = tmp_path / "titles"
    monkeypatch.setattr(completeness, "_titles_dir", lambda: folder)
    monkeypatch.setattr(completeness, "_pace", lambda *a: None)
    monkeypatch.setattr(completeness, "_titles_failed", {})
    return folder


@pytest.fixture
def site(monkeypatch):
    """A series whose one season is the fixture page; counts the loads."""
    calls = []

    def series_cls(url):
        calls.append(url)
        return SimpleNamespace(seasons=[fixture_season()])

    monkeypatch.setattr(
        completeness,
        "resolve_provider",
        lambda url: SimpleNamespace(series_cls=series_cls),
    )
    return calls


@pytest.fixture
def report(monkeypatch):
    row = {
        "folder": "Example",
        "where": "Default",
        "status": "incomplete",
        "series_url": URL,
    }
    monkeypatch.setitem(completeness._state, "report", {"checked": 1, "results": [row]})
    monkeypatch.setitem(completeness._state, "running", False)
    return row


EXPECTED = {
    "1": {
        "1": {"de": "Der Anfang & das Ende", "en": "The Beginning and the End"},
        "2": {"de": None, "en": "Only English"},
        "3": {"de": "Nur Deutsch", "en": None},
    }
}


def test_titles_are_read_from_the_season_page_without_episode_pages():
    # no_network would fail the test if an episode page were loaded
    assert completeness._collect_titles({}, fixture_season().episodes) == EXPECTED


def test_serienstream_titles_come_from_the_season_rows():
    season = SerienstreamSeason("https://serienstream.to/serie/example/staffel-2")
    season._SerienstreamSeason__html = """
        <tr onclick="window.location='/serie/example/staffel-2/episode-4'">
          <strong class="episode-title-ger">Vier</strong>
          <span class="episode-title-eng">Four</span>
        </tr>"""
    assert completeness._collect_titles({}, season.episodes) == {
        "2": {"4": {"de": "Vier", "en": "Four"}}
    }


def test_films_and_specials_are_keyed_like_the_page():
    assert completeness.episode_key(f"{URL}/filme/film-2") == ("films", 2)
    assert completeness.episode_key(f"{URL}/staffel-0/episode-3") == ("0", 3)
    assert completeness.episode_key(f"{URL}/staffel-12/episode-7/") == ("12", 7)
    assert completeness.episode_key(URL) is None


def test_a_miss_loads_the_site_once_then_the_disk_answers(site, titles_dir):
    assert completeness.episode_titles(URL) == EXPECTED
    assert completeness.episode_titles(URL) == EXPECTED
    assert site == [URL]
    assert len(list(titles_dir.glob("*.json"))) == 1


def test_titles_older_than_the_ttl_are_loaded_again(site, titles_dir):
    completeness.episode_titles(URL)
    stored = next(titles_dir.glob("*.json"))
    payload = json.loads(stored.read_text())
    payload["fetched"] = time.time() - completeness._TITLES_TTL - 1
    stored.write_text(json.dumps(payload))
    completeness.episode_titles(URL)
    assert site == [URL, URL]


def test_a_young_cache_entry_is_still_used(site, titles_dir):
    completeness.episode_titles(URL)
    stored = next(titles_dir.glob("*.json"))
    payload = json.loads(stored.read_text())
    payload["fetched"] = time.time() - completeness._TITLES_TTL + 60
    stored.write_text(json.dumps(payload))
    completeness.episode_titles(URL)
    assert site == [URL]


def test_a_failed_load_is_not_retried_right_away(monkeypatch):
    calls = []

    def broken(url):
        calls.append(url)
        raise OSError("site down")

    monkeypatch.setattr(
        completeness, "resolve_provider", lambda url: SimpleNamespace(series_cls=broken)
    )
    for _ in range(2):
        with pytest.raises((OSError, RuntimeError)):
            completeness.episode_titles(URL)
    assert calls == [URL]


@pytest.mark.parametrize(
    ("lang", "expected"),
    [("de", "Deutsch"), ("en", "English"), ("fr", "English")],
)
def test_the_ui_language_picks_the_title(lang, expected):
    assert completeness.pick_title({"de": "Deutsch", "en": "English"}, lang) == expected


def test_the_other_language_fills_in():
    assert completeness.pick_title({"de": None, "en": "English"}, "de") == "English"
    assert completeness.pick_title({"de": "Deutsch", "en": ""}, "en") == "Deutsch"
    assert completeness.pick_title({}, "de") is None


def test_the_endpoint_answers_in_the_ui_language(client, report, site):
    data = client.get(
        "/api/library/series/titles?folder=Example&where=Default&lang=de"
    ).get_json()
    season = data["titles"]["1"]
    assert season["1"]["title"] == "Der Anfang & das Ende"
    assert season["2"]["title"] == "Only English"
    assert season["3"]["title"] == "Nur Deutsch"

    data = client.get(
        "/api/library/series/titles?folder=Example&where=Default&lang=en"
    ).get_json()
    assert data["titles"]["1"]["1"]["title"] == "The Beginning and the End"
    assert data["titles"]["1"]["3"]["title"] == "Nur Deutsch"
    assert site == [URL]  # the second request came from the disk


def test_the_endpoint_needs_a_folder(client):
    assert client.get("/api/library/series/titles").status_code == 400


def test_an_unmatched_row_has_no_titles(client, report, site):
    report["series_url"] = None
    data = client.get(
        "/api/library/series/titles?folder=Example&where=Default"
    ).get_json()
    assert data == {"titles": {}}
    assert site == []


def test_a_failed_load_leaves_the_titles_out(client, report, monkeypatch):
    def broken(url):
        raise OSError("site down")

    monkeypatch.setattr(
        completeness, "resolve_provider", lambda url: SimpleNamespace(series_cls=broken)
    )
    response = client.get("/api/library/series/titles?folder=Example&where=Default")
    assert response.status_code == 502
    assert response.get_json()["titles"] == {}


def test_the_check_keeps_the_titles_it_scraped(site, titles_dir, monkeypatch):
    monkeypatch.setattr(
        completeness.db, "completeness_store_coverage", lambda *a, **k: None
    )
    monkeypatch.setattr(completeness, "downloaded_episode_owners", lambda *a, **k: {})
    monkeypatch.setattr(completeness, "_episode_languages", lambda *a, **k: {})
    completeness._coverage(URL, {(1, 1): "x"}, refresh=True)
    assert site == [URL]
    assert completeness.episode_titles(URL) == EXPECTED
    assert site == [URL]


def test_the_series_endpoint_names_the_folder(client, report, episode_file):
    path = episode_file("Example", 1, 1)
    data = client.get("/api/library/series?folder=Example&where=Default").get_json()
    assert data["folder_path"] == str(path.parent.parent)
