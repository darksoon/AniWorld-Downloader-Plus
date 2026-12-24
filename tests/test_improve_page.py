"""The improve page: its tabs, queueing a selection, posters of swaps."""

import re
from pathlib import Path

import pytest

from aniworld_plus.web import completeness, db, upgrades
from aniworld_plus.web.views import ADMIN_ENDPOINTS, api_upgrades

STATIC = (
    Path(__file__).resolve().parents[1] / "src" / "aniworld_plus" / "web" / "static"
)


def test_the_page_has_four_tabs_and_a_nav_entry(client):
    html = client.get("/improve").get_data(as_text=True)
    for tab in ("missing", "better", "sound", "waiting"):
        assert f'data-tab="{tab}"' in html
        assert f'id="panel-{tab}"' in html
    assert 'data-page="improve"' in client.get("/").get_data(as_text=True)
    assert "pages.improve" in ADMIN_ENDPOINTS


def test_without_the_library_there_is_no_missing_tab(client, monkeypatch):
    monkeypatch.setenv("ANIWORLD_ENABLE_LIBRARY", "0")
    html = client.get("/improve").get_data(as_text=True)
    assert 'data-tab="missing"' not in html and 'id="dubList"' not in html
    assert 'data-tab="sound"' not in html
    assert 'data-tab="better"' in html


@pytest.mark.parametrize(
    "script, words",
    [
        ("improve.js", ["improve.de.js"]),
        ("library_side.js", ["library.de.js"]),
    ],
)
def test_every_text_has_a_german_translation(script, words):
    js = (STATIC / script).read_text(encoding="utf-8")
    known = (STATIC / "i18n.js").read_text(encoding="utf-8")
    for name in words:
        known += (STATIC / "i18n" / name).read_text(encoding="utf-8")
    # library.check_stopping is shared with the library page
    known += (STATIC / "i18n" / "library.de.js").read_text(encoding="utf-8")
    keys = set(
        re.findall(r'"((?:improve|sound|upgrades|watchlist|library)\.[\w.]+)"', js)
    )
    assert len(keys) > 15
    assert not [key for key in keys if f'"{key}":' not in known]


@pytest.fixture
def missing(monkeypatch):
    titles = [
        {"folder": name, "where": where, "title": name, "missing": 1, "urls": ["u"]}
        for name, where in (("Frost", "Anime"), ("Frost", "Serien"), ("Witch", "Anime"))
    ]
    queued = []
    monkeypatch.setattr(completeness, "_missing_titles", lambda: list(titles))
    monkeypatch.setattr(completeness, "_pace", lambda: None)

    def queue(folder, where, urls):
        queued.append((folder, where))
        return {"status": "queued", "episodes": len(urls)}

    monkeypatch.setattr("aniworld_plus.web.autosync.queue_missing", queue)
    return queued


def test_only_the_picked_titles_are_queued(missing):
    result = completeness.queue_all_missing(only={("Frost", "Serien")})
    assert missing == [("Frost", "Serien")]
    assert result["queued"] == 1 and result["titles"] == 1


def test_without_a_selection_everything_is_queued(missing):
    assert completeness.queue_all_missing()["titles"] == 3


def test_the_endpoint_passes_the_selection_on(client, monkeypatch):
    asked = []
    monkeypatch.setattr(
        completeness, "start_queue_all_missing", lambda only: asked.append(only) or {}
    )
    url = "/api/library/queue-all-missing/start"
    body = {"titles": [{"folder": "Frost", "where": "Anime"}, {"folder": "Witch"}]}
    assert client.post(url, json=body).status_code == 202
    assert client.post(url, json={}).status_code == 202
    assert asked == [{("Frost", "Anime"), ("Witch", "")}, None]


@pytest.mark.parametrize(
    "body",
    [
        {"titles": []},
        {"titles": None},
        {"titles": "Frost"},
        {"titles": ["Frost"]},
        {"titles": [{"folder": ""}]},
        {"titles": [{"folder": "Frost", "where": 3}]},
        ["Frost"],
    ],
)
def test_an_unusable_selection_never_queues_everything(client, monkeypatch, body):
    asked = []
    monkeypatch.setattr(
        completeness, "start_queue_all_missing", lambda only: asked.append(only) or {}
    )
    response = client.post("/api/library/queue-all-missing/start", json=body)
    assert response.status_code == 400
    assert not asked


ROOTS = [
    ("Default", None, Path("/m")),
    ("Filme", 3, Path("/m/Filme")),
    ("Serien", 4, Path("/s")),
]


@pytest.mark.parametrize(
    "path, separated, expected",
    [
        ("/m/Filme/Hut (2026)/Hut.mkv", False, "folder=Hut+%282026%29&path_id=3"),
        ("/m/Frost/Season 1/e.mkv", False, "folder=Frost"),
        ("/s/german-dub/Frost/Season 1/e.mkv", True, "folder=Frost&path_id=4&lang"),
        ("/m/Filme/Hut.mkv", False, None),  # no folder of its own
        ("/other/Hut/Hut.mkv", False, None),
    ],
)
def test_the_poster_of_a_swap_comes_from_its_title_folder(path, separated, expected):
    poster = api_upgrades._poster(path, ROOTS, separated)
    if expected is None:
        assert poster is None
    else:
        assert poster.startswith("/api/library/poster?" + expected)


def test_the_list_of_swaps_names_a_poster(client, downloads):
    with db.session() as conn:
        upgrades._ensure(conn)
        conn.execute(
            "INSERT INTO homelab_upgrades (kind, title, source_url, path) "
            "VALUES ('library', 'Hut', 'https://x.test/1', ?)",
            (str(downloads / "Hut" / "Hut.mkv"),),
        )
    entry = client.get("/api/upgrades").get_json()["entries"][0]
    assert entry["poster"] == "/api/library/poster?folder=Hut"
