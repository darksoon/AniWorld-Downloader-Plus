"""Matching a library folder by hand, the AutoSync cloud and filling gaps."""

from types import SimpleNamespace

import pytest

from aniworld.models.common import naming
from aniworld.web import autosync, completeness, db

KONOSUBA = (
    "https://aniworld.to/anime/stream/konosuba-gods-blessing-on-this-wonderful-world"
)


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    monkeypatch.setattr(completeness, "_REQUEST_INTERVAL", 0)
    monkeypatch.setattr(completeness, "_RETRY_DELAYS", (0, 0))


# --- storage ---------------------------------------------------------------


def test_a_folder_match_is_stored_and_removed():
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    assert db.get_folder_match("Kono Suba") == {
        "series_url": KONOSUBA,
        "title": "KonoSuba",
    }
    assert db.folder_matches_for_series(KONOSUBA) == ["Kono Suba"]
    db.remove_folder_match("Kono Suba")
    assert db.get_folder_match("Kono Suba") is None


def test_a_manual_match_replaces_the_cached_one():
    db.completeness_store_match(
        "Kono Suba", "https://aniworld.to/anime/stream/wrong", "x"
    )
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    assert db.completeness_cached_match("Kono Suba") is None


def test_clearing_the_cache_keeps_manual_matches():
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    db.completeness_clear_cache()
    assert db.get_folder_match("Kono Suba") is not None


# --- the check -------------------------------------------------------------


def test_a_manual_match_wins_even_when_refreshing(monkeypatch):
    def search(keyword):
        raise AssertionError("should not search a folder matched by hand")

    monkeypatch.setattr(completeness, "search_query", search)
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    assert completeness._match_series_url("Kono Suba", refresh=True) == (
        KONOSUBA,
        "KonoSuba",
        None,
    )


def test_a_row_says_whether_it_is_manual_and_on_autosync(monkeypatch, tmp_path):
    folder = tmp_path / "Kono Suba"
    folder.mkdir()
    monkeypatch.setattr(completeness, "episode_files_in_folder", lambda f: {(1, 1)})
    monkeypatch.setattr(
        completeness, "_coverage", lambda url, have, refresh=False: (2, ["e2"])
    )
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    row = completeness._check_folder(folder, "Default")
    assert row["manual"] is True
    assert row["autosync"] is True
    db.add_autosync_exclusion(KONOSUBA, "KonoSuba")
    assert completeness._check_folder(folder, "Default")["autosync"] is False


def test_the_cloud_toggles_the_exclusion():
    completeness.set_autosync(KONOSUBA, False, "KonoSuba")
    assert db.is_autosync_excluded(KONOSUBA)
    completeness.set_autosync(KONOSUBA, True)
    assert not db.is_autosync_excluded(KONOSUBA)


# --- endpoints -------------------------------------------------------------


def test_match_endpoint_needs_a_supported_url(client):
    response = client.post(
        "/api/library/match",
        json={"folder": "Kono Suba", "series_url": "https://x.test/a"},
    )
    assert response.status_code == 400
    assert db.get_folder_match("Kono Suba") is None


def test_match_endpoint_refuses_a_path(client):
    response = client.post(
        "/api/library/match", json={"folder": "../etc", "series_url": KONOSUBA}
    )
    assert response.status_code == 400


def test_match_endpoint_stores_the_match(client):
    response = client.post(
        "/api/library/match",
        json={"folder": "Kono Suba", "series_url": KONOSUBA, "title": "KonoSuba"},
    )
    assert response.status_code == 200
    assert db.get_folder_match("Kono Suba")["series_url"] == KONOSUBA
    assert (
        client.post(
            "/api/library/match/clear", json={"folder": "Kono Suba"}
        ).status_code
        == 200
    )
    assert db.get_folder_match("Kono Suba") is None


def test_cloud_endpoint(client):
    response = client.post(
        "/api/library/autosync", json={"series_url": KONOSUBA, "enabled": False}
    )
    assert response.get_json() == {"ok": True, "enabled": False}
    assert db.is_autosync_excluded(KONOSUBA)


def test_queue_missing_for_an_unknown_folder_is_404(client):
    response = client.post("/api/library/queue-missing", json={"folder": "Nope"})
    assert response.status_code == 404


# --- AutoSync --------------------------------------------------------------


def _feed(monkeypatch, title, slug):
    monkeypatch.setattr(
        autosync,
        "fetch_new_episodes",
        lambda: [
            {
                "title": title,
                "url": f"https://aniworld.to/anime/stream/{slug}/staffel-1/episode-5",
                "languages": ["german"],
            }
        ],
    )


def test_autosync_finds_a_folder_matched_by_hand(monkeypatch, downloads):
    (downloads / "Kono Suba").mkdir()
    _feed(
        monkeypatch,
        "KonoSuba: God's blessing",
        "konosuba-gods-blessing-on-this-wonderful-world",
    )
    assert autosync.find_candidates() == []
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    assert [c["folder"].name for c in autosync.find_candidates()] == ["Kono Suba"]


def test_a_folder_matched_to_another_series_is_not_claimed_by_its_name(
    monkeypatch, downloads
):
    (downloads / "Naruto").mkdir()
    db.set_folder_match("Naruto", "https://aniworld.to/anime/stream/naruto-shippuden")
    _feed(monkeypatch, "Naruto", "naruto")
    assert autosync.find_candidates() == []


def test_backfill_takes_series_with_gaps_that_are_not_switched_off(downloads):
    for name in ("Kono Suba", "Done Show", "Manual Show"):
        (downloads / name).mkdir()
    done = "https://aniworld.to/anime/stream/done-show"
    manual = "https://aniworld.to/anime/stream/manual-show"
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    db.completeness_store_match("Done Show", done, "Done Show")
    db.completeness_store_match("Manual Show", manual, "Manual Show")
    db.completeness_store_coverage(KONOSUBA, "sig", 10, ["e9", "e10"])
    db.completeness_store_coverage(done, "sig", 10, [])
    db.completeness_store_coverage(manual, "sig", 10, ["e1"])
    db.add_autosync_exclusion(manual, "Manual Show")

    candidates = autosync.backfill_candidates()
    assert [c["folder"].name for c in candidates] == ["Kono Suba"]
    assert candidates[0]["backfill"] is True


# --- download path -----------------------------------------------------------


def test_a_download_goes_into_the_folder_matched_by_hand(tmp_path):
    (tmp_path / "Kono Suba").mkdir()
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    episode = SimpleNamespace(series=SimpleNamespace(url=KONOSUBA))
    assert naming._tied_folder(tmp_path, episode) == tmp_path / "Kono Suba"


def test_no_tied_folder_without_a_match(tmp_path):
    (tmp_path / "Kono Suba").mkdir()
    episode = SimpleNamespace(series=SimpleNamespace(url=KONOSUBA))
    assert naming._tied_folder(tmp_path, episode) is None
