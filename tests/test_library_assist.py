"""Matching a library folder by hand, the AutoSync cloud and filling gaps."""

from types import SimpleNamespace

import pytest

from aniworld_plus.models.common import naming
from aniworld_plus.web import autosync, completeness, db

KONOSUBA = (
    "https://aniworld.to/anime/stream/konosuba-gods-blessing-on-this-wonderful-world"
)


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    monkeypatch.setattr(completeness, "_REQUEST_INTERVAL", 0)
    monkeypatch.setattr(completeness, "_SEARCH_INTERVAL", 0)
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
    monkeypatch.setattr(
        completeness, "episode_files_in_folder", lambda f, strict=False: {(1, 1)}
    )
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


def test_a_link_the_site_does_not_have_keeps_the_old_match(client, monkeypatch):
    """#15: a 404 page must not replace a working match and leave an error."""
    db.set_folder_match("Kono Suba", KONOSUBA, "KonoSuba")
    monkeypatch.setattr(completeness, "_refresh_row", lambda *a, **k: None)
    monkeypatch.setattr(
        completeness,
        "_report_row",
        lambda folder, where: {
            "folder": folder,
            "status": "error",
            "reason": "404 Client Error: Not Found for url",
        },
    )
    response = client.post(
        "/api/library/match",
        json={
            "folder": "Kono Suba",
            "series_url": "https://aniworld.to/anime/stream/konosuba-typo",
        },
    )
    assert response.status_code == 404
    assert db.get_folder_match("Kono Suba")["series_url"] == KONOSUBA


def test_a_404_without_an_old_match_leaves_none(client, monkeypatch):
    monkeypatch.setattr(completeness, "_refresh_row", lambda *a, **k: None)
    monkeypatch.setattr(
        completeness,
        "_report_row",
        lambda folder, where: {"status": "error", "reason": "404 Client Error"},
    )
    response = client.post(
        "/api/library/match",
        json={"folder": "Kono Suba", "series_url": KONOSUBA + "-typo"},
    )
    assert response.status_code == 404
    assert db.get_folder_match("Kono Suba") is None


def test_queue_states_mark_the_running_episode():
    """#14: the series page shows queued and running episodes as such."""
    ep1, ep2 = KONOSUBA + "/staffel-1/episode-1", KONOSUBA + "/staffel-1/episode-2"
    qid = db.add_to_queue("KonoSuba", KONOSUBA, [ep1, ep2], "German Sub", "VOE")
    assert db.episode_queue_states(KONOSUBA) == {ep1: "queued", ep2: "queued"}
    with db.session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = 'running', current_url = ? WHERE id = ?",
            (ep2, qid),
        )
    assert db.episode_queue_states(KONOSUBA) == {ep1: "queued", ep2: "downloading"}
    # another library is another copy
    assert db.episode_queue_states(KONOSUBA, custom_path_id=7) == {}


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


# --- audit follow-ups --------------------------------------------------------


def test_backfill_skips_a_loose_match_it_would_not_write_into(downloads):
    url = "https://aniworld.to/anime/stream/rascal-does-not-dream-of-bunny-girl-senpai"
    (downloads / "Bunny Girl Senpai").mkdir()
    db.completeness_store_match(
        "Bunny Girl Senpai", url, "Rascal Does Not Dream of Bunny Girl Senpai"
    )
    db.completeness_store_coverage(url, "sig", 13, ["e13"])
    assert autosync.backfill_candidates() == []
    # Tied by hand it is fine: the download goes there
    db.set_folder_match("Bunny Girl Senpai", url, "Rascal")
    assert [c["folder"].name for c in autosync.backfill_candidates()] == [
        "Bunny Girl Senpai"
    ]


def test_backfill_is_capped_and_leaves_recent_attempts_alone(downloads):
    for n in range(5):
        url = f"https://aniworld.to/anime/stream/show-{n}"
        (downloads / f"Show {n}").mkdir()
        db.set_folder_match(f"Show {n}", url, f"Show {n}")
        db.completeness_store_coverage(url, "sig", 10, ["e1"])
    first = autosync.backfill_candidates(limit=3)
    assert len(first) == 3
    for c in first:
        db.mark_backfill_attempt(c["series_url"], str(c["folder"]))
    rest = autosync.backfill_candidates(limit=3)
    assert len(rest) == 2
    assert not {c["folder"].name for c in rest} & {c["folder"].name for c in first}


def test_filling_gaps_leaves_out_movies_and_specials():
    def season(number, urls, movies=False):
        return SimpleNamespace(
            season_number=number,
            are_movies=movies,
            episodes=[SimpleNamespace(url=u, season_number=number) for u in urls],
        )

    series = SimpleNamespace(
        seasons=[season(0, ["s0e1"]), season(1, ["s1e1"]), season(1, ["m1"], True)]
    )
    autosync_missing = autosync._missing_episodes
    import aniworld_plus.web.autosync as mod

    orig = mod.downloaded_episode_owners
    mod.downloaded_episode_owners = lambda *a, **k: {}
    try:
        assert autosync_missing(series, set(), skip_extras=True) == ["s1e1"]
        assert autosync_missing(series, set()) == ["s0e1", "s1e1", "m1"]
    finally:
        mod.downloaded_episode_owners = orig


def test_filling_gaps_skips_episodes_not_out_in_the_copys_language():
    season = SimpleNamespace(
        season_number=2,
        are_movies=False,
        episodes=[
            SimpleNamespace(url=u, season_number=2) for u in ("e10", "e11", "e12")
        ],
        episode_languages={"e10": ("German Dub",), "e11": ("German Sub",), "e12": ()},
    )
    series = SimpleNamespace(seasons=[season])
    import aniworld_plus.web.autosync as mod

    orig = mod.downloaded_episode_owners
    mod.downloaded_episode_owners = lambda *a, **k: {}
    try:
        missing = autosync._missing_episodes
        assert missing(series, set(), language="German Dub") == ["e10"]
        assert missing(series, set(), language="German Sub") == ["e11"]
        assert missing(series, set()) == ["e10", "e11", "e12"]
    finally:
        mod.downloaded_episode_owners = orig


def test_a_hand_tied_folder_wins_without_reuse_and_blocks_name_matches(tmp_path):
    (tmp_path / "Naruto").mkdir()
    db.set_folder_match("Naruto", "https://aniworld.to/anime/stream/naruto-shippuden")
    naruto = SimpleNamespace(
        series=SimpleNamespace(url="https://aniworld.to/anime/stream/naruto")
    )
    shippuden = SimpleNamespace(
        series=SimpleNamespace(url="https://aniworld.to/anime/stream/naruto-shippuden")
    )
    assert naming._tied_elsewhere("Naruto", naruto) is True
    assert naming._tied_elsewhere("Naruto", shippuden) is False
    assert naming._tied_folder(tmp_path, shippuden) == tmp_path / "Naruto"


def test_match_endpoint_refuses_an_episode_url(client):
    response = client.post(
        "/api/library/match",
        json={"folder": "Kono Suba", "series_url": KONOSUBA + "/staffel-1/episode-1"},
    )
    assert response.status_code == 400


def test_queue_missing_reports_site_trouble_as_502(client, monkeypatch):
    def boom(folder, where=None, episodes=None):
        raise RuntimeError("timeout")

    monkeypatch.setattr(autosync, "queue_missing", boom)
    response = client.post("/api/library/queue-missing", json={"folder": "X"})
    assert response.status_code == 502
    error = response.get_json()["error"]
    assert "Could not load the series" in error
    assert "timeout" not in error  # raw exception text stays in the log


def test_queue_missing_passes_the_picked_episodes_on(client, monkeypatch):
    seen = {}

    def fake(folder, where=None, episodes=None, source=None):
        seen.update(folder=folder, episodes=episodes)
        return {"status": "queued", "episodes": 1}

    monkeypatch.setattr(autosync, "queue_missing", fake)
    response = client.post(
        "/api/library/queue-missing",
        json={"folder": "X", "episodes": ["https://aniworld.to/a/staffel-1/episode-2"]},
    )
    assert response.status_code == 200
    assert seen == {
        "folder": "X",
        "episodes": ["https://aniworld.to/a/staffel-1/episode-2"],
    }


@pytest.mark.parametrize("episodes", [[], "x", [1]])
def test_queue_missing_refuses_bad_episode_lists(client, episodes):
    response = client.post(
        "/api/library/queue-missing", json={"folder": "X", "episodes": episodes}
    )
    assert response.status_code == 400


# --- #13: "dub pending" episodes loaded in another language -----------------


def test_queue_language_passes_folder_episodes_and_language(client, monkeypatch):
    seen = {}

    def fake(folder, where, episodes, language):
        seen.update(folder=folder, where=where, episodes=episodes, language=language)
        return {"status": "queued", "episodes": 1, "language": language}

    monkeypatch.setattr(autosync, "queue_in_language", fake)
    url = "https://aniworld.to/anime/stream/x/staffel-1/episode-2"
    response = client.post(
        "/api/library/queue-language",
        json={"folder": "X", "episodes": [url], "language": "German Sub"},
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "queued"
    assert seen == {
        "folder": "X",
        "where": None,
        "episodes": [url],
        "language": "German Sub",
    }


@pytest.mark.parametrize(
    "body",
    [
        {"folder": "X", "episodes": ["u"]},
        {"folder": "X", "episodes": [], "language": "German Sub"},
        {"folder": "X", "episodes": "u", "language": "German Sub"},
        {"episodes": ["u"], "language": "German Sub"},
    ],
)
def test_queue_language_refuses_bad_requests(client, body):
    assert client.post("/api/library/queue-language", json=body).status_code == 400


def test_queue_language_refuses_an_unknown_language(client):
    response = client.post(
        "/api/library/queue-language",
        json={"folder": "X", "episodes": ["u"], "language": "Klingon"},
    )
    assert response.status_code == 400


def test_queue_language_for_an_unknown_folder_is_404(client):
    response = client.post(
        "/api/library/queue-language",
        json={"folder": "Nope", "episodes": ["u"], "language": "German Sub"},
    )
    assert response.status_code == 404
