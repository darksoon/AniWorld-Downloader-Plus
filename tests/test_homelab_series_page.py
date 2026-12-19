"""The per-series page and its read-only data endpoint."""

import pytest

from aniworld_plus.web import completeness, db
from aniworld_plus.web.media import episode_files_in_folder

URL = "https://aniworld.to/anime/stream/naruto"


@pytest.fixture
def report(monkeypatch):
    def install(*rows):
        monkeypatch.setitem(
            completeness._state, "report", {"checked": len(rows), "results": list(rows)}
        )
        monkeypatch.setitem(completeness._state, "running", False)

    return install


def test_the_page_is_served(client):
    response = client.get("/series?folder=Naruto&where=Default")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "series.js" in body
    assert 'data-page="series"' in body


def test_the_page_closes_when_the_library_is_off(client, monkeypatch):
    monkeypatch.setenv("ANIWORLD_ENABLE_LIBRARY", "0")
    assert client.get("/series?folder=x").status_code == 404
    assert client.get("/api/library/series?folder=x").status_code == 404


def test_a_folder_is_required(client):
    assert client.get("/api/library/series").status_code == 400


def test_an_unknown_title_has_no_row(client, report):
    report({"folder": "Other", "where": "Default", "status": "complete"})
    response = client.get("/api/library/series?folder=Naruto&where=Default")
    assert response.status_code == 200
    assert response.get_json()["row"] is None


def test_the_where_must_match_too(client, report):
    report({"folder": "Naruto", "where": "Anime", "status": "complete"})
    data = client.get("/api/library/series?folder=Naruto&where=Default").get_json()
    assert data["row"] is None


def test_a_row_comes_with_its_files_poster_and_waiting_episodes(
    client, report, episode_file
):
    episode_file("Naruto", 1, 1)
    path = episode_file("Naruto", 1, 2)
    waiting = f"{URL}/staffel-1/episode-3"
    later = f"{URL}/staffel-1/episode-4"
    missing = f"{URL}/staffel-1/episode-5"
    report(
        {
            "folder": "Naruto",
            "where": "Default",
            "status": "incomplete",
            "series_url": URL,
            "languages": ["German Dub"],
            "missing_episodes": [missing],
            "waiting": 1,
            "unreleased": 1,
        }
    )
    have = episode_files_in_folder(path.parent.parent)
    db.completeness_store_coverage(
        URL,
        completeness._have_signature(have),
        5,
        {waiting: ["German Sub"], later: [], missing: ["German Dub"]},
    )

    data = client.get("/api/library/series?folder=Naruto&where=Default").get_json()
    assert data["row"]["folder"] == "Naruto"
    assert data["present"] == [[1, 1], [1, 2]]
    assert data["waiting_episodes"] == [waiting]
    assert data["unreleased_episodes"] == [later]
    assert data["poster"] == "/api/library/poster?folder=Naruto"
    assert data["running"] is False


def test_a_changed_folder_leaves_the_waiting_list_empty(client, report, episode_file):
    episode_file("Naruto", 1, 1)
    report(
        {
            "folder": "Naruto",
            "where": "Default",
            "status": "incomplete",
            "series_url": URL,
            "waiting": 1,
        }
    )
    db.completeness_store_coverage(URL, "another signature", 3, {"x": ["German Sub"]})
    data = client.get("/api/library/series?folder=Naruto&where=Default").get_json()
    assert data["present"] == [[1, 1]]
    assert data["waiting_episodes"] == []
