"""Caching for the library completeness check (issue #405).

The fresh_db fixture (conftest) gives each test an empty database with the
cache tables, and no_network blocks real requests, so the search and provider
calls below are all stubbed.
"""

from types import SimpleNamespace

import pytest

from aniworld_plus.web import completeness, db


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    monkeypatch.setattr(completeness, "_REQUEST_INTERVAL", 0)
    monkeypatch.setattr(completeness, "_SEARCH_INTERVAL", 0)
    monkeypatch.setattr(completeness, "_RETRY_DELAYS", (0, 0))


def _results(url, title):
    return [{"title": title, "url": url}]


def _season(urls):
    return SimpleNamespace(episodes=[SimpleNamespace(url=u) for u in urls])


def _provider(fetches, urls):
    def provider(url):
        fetches.append(url)
        return SimpleNamespace(
            series_cls=lambda url: SimpleNamespace(seasons=[_season(urls)])
        )

    return provider


# --- match cache ------------------------------------------------------------


def test_match_is_cached_and_not_searched_again(monkeypatch):
    calls = []

    def fake_search(keyword):
        calls.append(keyword)
        return _results("https://aniworld.to/anime/stream/blood-lad", "Blood Lad")

    monkeypatch.setattr(completeness, "search_query", fake_search)
    monkeypatch.setattr(completeness, "normalize_url", lambda u: u)

    folder = "Blood Lad (2013) [imdbid-x]"
    url1, _t1, reason1 = completeness._match_series_url(folder)
    url2, _t2, reason2 = completeness._match_series_url(folder)

    assert url1 == url2 == "https://aniworld.to/anime/stream/blood-lad"
    assert reason1 is None and reason2 is None
    assert calls == ["Blood Lad"]  # searched once; second call from cache
    assert db.completeness_cached_match(folder)["series_url"] == url1


def test_refresh_bypasses_the_match_cache(monkeypatch):
    db.completeness_store_match("Folder", "https://aniworld.to/old", "Old")
    monkeypatch.setattr(completeness, "normalize_url", lambda u: u)
    monkeypatch.setattr(
        completeness,
        "search_query",
        lambda kw: _results("https://aniworld.to/new", "Folder"),
    )

    url, _title, _reason = completeness._match_series_url("Folder", refresh=True)
    assert url == "https://aniworld.to/new"
    assert (
        db.completeness_cached_match("Folder")["series_url"]
        == "https://aniworld.to/new"
    )


def test_a_miss_is_remembered_but_never_returned_as_a_match(monkeypatch):
    calls = []

    def fake_search(keyword):
        calls.append(keyword)
        return [{"title": "Other", "url": "u"}]

    monkeypatch.setattr(completeness, "search_query", fake_search)
    monkeypatch.setattr(completeness, "normalize_url", lambda u: u)

    url, _t, reason = completeness._match_series_url("Bunny Girl Senpai")
    searched = len(calls)
    again, _t2, reason2 = completeness._match_series_url("Bunny Girl Senpai")

    assert url is None and again is None
    assert reason == reason2 == "no-match"
    assert len(calls) == searched  # second run did not search again
    assert db.completeness_cached_match("Bunny Girl Senpai") is None


def test_a_miss_is_searched_again_on_refresh(monkeypatch):
    db.completeness_store_match("Folder", "", "")
    monkeypatch.setattr(completeness, "normalize_url", lambda u: u)
    monkeypatch.setattr(
        completeness,
        "search_query",
        lambda kw: _results("https://aniworld.to/x", "Folder"),
    )
    url, _t, _r = completeness._match_series_url("Folder", refresh=True)
    assert url == "https://aniworld.to/x"


def test_a_failed_search_is_not_remembered_as_a_miss(monkeypatch):
    def broken(keyword):
        raise OSError("down")

    monkeypatch.setattr(completeness, "search_query", broken)
    _url, _t, reason = completeness._match_series_url("Folder")
    assert reason == "search-failed"
    assert not db.completeness_recent_miss("Folder", 3600)


def test_the_last_report_survives_a_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(completeness, "_report_path", lambda: tmp_path / "r.json")
    report = {"checked": 1, "results": [{"folder": "A", "status": "complete"}]}
    monkeypatch.setitem(completeness._state, "report", report)
    completeness._save_report(report)
    monkeypatch.setitem(completeness._state, "report", None)
    monkeypatch.setitem(completeness._state, "running", False)

    assert completeness.state()["report"] == report


def test_only_the_default_and_anime_paths_are_checked_when_one_is_marked(
    monkeypatch, tmp_path
):
    roots = [
        ("Default", None, tmp_path / "d"),
        ("Anime", 1, tmp_path / "a"),
        ("Filme", 2, tmp_path / "f"),
    ]
    monkeypatch.setattr(completeness.paths, "download_roots", lambda: roots)
    monkeypatch.setattr(
        completeness.db,
        "get_custom_paths",
        lambda: [
            {"id": 1, "default_sites": "aniworld"},
            {"id": 2, "default_sites": ""},
        ],
    )
    assert [r[0] for r in completeness._check_roots()] == ["Default", "Anime"]

    monkeypatch.setattr(
        completeness.db, "get_custom_paths", lambda: [{"id": 2, "default_sites": ""}]
    )
    assert [r[0] for r in completeness._check_roots()] == ["Default", "Anime", "Filme"]


# --- coverage cache ---------------------------------------------------------


def test_coverage_is_cached_per_signature(monkeypatch):
    fetches = []
    monkeypatch.setattr(
        completeness, "resolve_provider", _provider(fetches, ["a", "b", "c"])
    )
    monkeypatch.setattr(
        completeness, "downloaded_episode_owners", lambda eps, have, strict: {}
    )

    url = "https://aniworld.to/anime/stream/x"
    t1, m1, _ = completeness._coverage(url, have={(1, 1)})
    t2, m2, _ = completeness._coverage(url, have={(1, 1)})

    assert t1 == t2 == 3 and m1 == m2
    assert fetches == [url]  # second call served from cache


def test_coverage_refetches_when_have_changes(monkeypatch):
    fetches = []
    monkeypatch.setattr(
        completeness, "resolve_provider", _provider(fetches, ["a", "b"])
    )
    monkeypatch.setattr(
        completeness, "downloaded_episode_owners", lambda eps, have, strict: {}
    )

    url = "https://aniworld.to/anime/stream/y"
    completeness._coverage(url, have=set())
    completeness._coverage(url, have={(1, 1)})  # downloaded something -> new signature
    assert len(fetches) == 2


def test_coverage_refresh_bypasses_cache(monkeypatch):
    fetches = []
    monkeypatch.setattr(completeness, "resolve_provider", _provider(fetches, ["a"]))
    monkeypatch.setattr(
        completeness, "downloaded_episode_owners", lambda eps, have, strict: {}
    )

    url = "https://aniworld.to/anime/stream/z"
    completeness._coverage(url, have=set())
    completeness._coverage(url, have=set(), refresh=True)
    assert len(fetches) == 2


# --- coverage cache, database level (deterministic TTL) ---------------------


def test_coverage_cache_ttl_and_signature():
    db.completeness_store_coverage("u", "sig", 5, ["m1", "m2"])
    assert db.completeness_cached_coverage("u", "sig", 999) == (
        5,
        ["m1", "m2"],
        None,
    )  # fresh
    assert db.completeness_cached_coverage("u", "sig", None) == (
        5,
        ["m1", "m2"],
        None,
    )  # no TTL
    assert db.completeness_cached_coverage("u", "sig", -1) is None  # treated as stale
    assert (
        db.completeness_cached_coverage("u", "other", 999) is None
    )  # signature differs


def test_store_coverage_keeps_fresh_sibling_signatures():
    # Two language folders of the same series are checked in one run: both
    # signatures are fresh and must survive (no eviction war).
    db.completeness_store_coverage("u2", "sigA", 1, [])
    db.completeness_store_coverage("u2", "sigB", 2, [])
    assert db.completeness_cached_coverage("u2", "sigA", 999) == (1, [], None)
    assert db.completeness_cached_coverage("u2", "sigB", 999) == (2, [], None)


def test_store_coverage_prunes_stale_superseded_signature():
    db.completeness_store_coverage("u3", "old", 1, [])
    with db.session() as conn:
        conn.execute(
            "UPDATE completeness_coverage_cache "
            "SET fetched_at = datetime('now', '-60 days') WHERE have_sig = 'old'"
        )
    db.completeness_store_coverage("u3", "new", 2, [])  # a later run, new signature
    assert (
        db.completeness_cached_coverage("u3", "old", 999999) is None
    )  # stale -> pruned
    assert db.completeness_cached_coverage("u3", "new", 999) == (2, [], None)


def test_clear_cache_drops_everything(monkeypatch):
    db.completeness_store_match("f", "u", "t")
    db.completeness_store_coverage("u", "sig", 1, [])
    db.completeness_clear_cache()
    assert db.completeness_cached_match("f") is None
    assert db.completeness_cached_coverage("u", "sig", 999) is None


def test_ttl_zero_means_no_time_limit(monkeypatch):
    monkeypatch.setenv("ANIWORLD_COMPLETENESS_CACHE_TTL", "0")
    assert completeness._cache_ttl() is None
    monkeypatch.setenv("ANIWORLD_COMPLETENESS_CACHE_TTL", "-5")
    assert completeness._cache_ttl() == completeness._DEFAULT_CACHE_TTL
    monkeypatch.setenv("ANIWORLD_COMPLETENESS_CACHE_TTL", "junk")
    assert completeness._cache_ttl() == completeness._DEFAULT_CACHE_TTL


def test_an_empty_scrape_is_not_cached(monkeypatch):
    fetches = []
    monkeypatch.setattr(completeness, "resolve_provider", _provider(fetches, []))
    monkeypatch.setattr(
        completeness, "downloaded_episode_owners", lambda eps, have, strict: {}
    )
    url = "https://aniworld.to/anime/stream/empty"
    assert completeness._coverage(url, have=set()) == (0, {}, [])
    completeness._coverage(url, have=set())
    assert len(fetches) == 2  # nothing cached, so it scraped again


def test_clear_endpoint_needs_json(client):
    assert client.post("/api/library/cache/clear").status_code == 415
    assert client.post("/api/library/cache/clear", json={}).status_code == 200


def test_refresh_is_only_read_from_the_body(client, monkeypatch):
    import time

    seen = []
    monkeypatch.setattr(completeness, "run_check", lambda **kw: seen.append(kw))

    def post_and_wait(*args, **kwargs):
        before = len(seen)
        assert client.post(*args, **kwargs).status_code == 200
        for _ in range(100):
            if len(seen) > before:
                break
            time.sleep(0.01)
        completeness._state["running"] = False  # the stub does not clear it

    post_and_wait("/api/library/check?refresh=1", json={})
    post_and_wait("/api/library/check", json={"refresh": True})
    assert [kw["refresh"] for kw in seen] == [False, True]


# --- audit fixes ------------------------------------------------------------
def test_a_refresh_that_finds_nothing_keeps_the_old_match(monkeypatch):
    db.completeness_store_match("Folder", "https://aniworld.to/good", "Good")
    monkeypatch.setattr(completeness, "normalize_url", lambda u: u)
    monkeypatch.setattr(completeness, "search_query", lambda kw: [])

    url, _t, reason = completeness._match_series_url("Folder", refresh=True)

    assert url is None and reason == "no-match"
    assert (
        db.completeness_cached_match("Folder")["series_url"]
        == "https://aniworld.to/good"
    )


def test_hand_matched_folders_outside_the_anime_paths_are_checked(
    monkeypatch, tmp_path
):
    anime, films = tmp_path / "a", tmp_path / "f"
    (anime / "Naruto").mkdir(parents=True)
    (films / "Matched Show").mkdir(parents=True)
    (films / "Some Film (2020)").mkdir(parents=True)
    roots = [("Anime", 1, anime), ("Filme", 2, films)]
    monkeypatch.setattr(completeness.paths, "download_roots", lambda: roots)
    monkeypatch.setattr(completeness.paths, "lang_separation_enabled", lambda: False)
    monkeypatch.setattr(
        completeness.db,
        "get_custom_paths",
        lambda: [
            {"id": 1, "default_sites": "aniworld"},
            {"id": 2, "default_sites": ""},
        ],
    )
    monkeypatch.setattr(
        completeness.db, "all_folder_matches", lambda: {"Matched Show": {}}
    )

    names = [item[0].name for item in completeness._title_folders()]
    assert names == ["Naruto", "Matched Show"]


def test_refresh_row_drops_a_folder_that_is_gone(monkeypatch, tmp_path):
    monkeypatch.setattr(completeness, "_report_path", lambda: tmp_path / "r.json")
    monkeypatch.setattr(
        completeness.paths, "download_roots", lambda: [("L", 1, tmp_path)]
    )
    report = {
        "checked": 2,
        "results": [
            {"folder": "Gone", "status": "no-match"},
            {"folder": "Kept", "status": "complete"},
        ],
    }
    monkeypatch.setitem(completeness._state, "report", report)
    monkeypatch.setitem(completeness._state, "running", False)

    completeness._refresh_row("Gone")

    assert [r["folder"] for r in report["results"]] == ["Kept"]
    assert report["checked"] == 1 and report["unmatched"] == 0
    assert completeness._load_report()["checked"] == 1


def test_a_replaced_report_is_not_written_over_the_new_one(monkeypatch, tmp_path):
    monkeypatch.setattr(completeness, "_report_path", lambda: tmp_path / "r.json")
    new = {"checked": 5, "results": []}
    monkeypatch.setitem(completeness._state, "report", new)
    completeness._save_report(new)
    completeness._save_report({"checked": 1, "results": []})  # stale, ignored

    assert completeness._load_report()["checked"] == 5


def test_a_broken_report_file_is_ignored(monkeypatch, tmp_path):
    path = tmp_path / "r.json"
    path.write_text('{"results": "nope"}')
    monkeypatch.setattr(completeness, "_report_path", lambda: path)
    assert completeness._load_report() is None


def test_films_and_specials_are_extras_not_gaps():
    from aniworld_plus.web.completeness import is_extra_url

    base = "https://aniworld.to/anime/stream/blood-lad"
    assert is_extra_url(f"{base}/filme/film-1")
    assert is_extra_url(f"{base}/staffel-0/episode-2")
    assert not is_extra_url(f"{base}/staffel-1/episode-10")
    assert not is_extra_url(f"{base}/staffel-10/episode-1")
    assert not is_extra_url(None)


def test_refresh_row_keeps_rows_while_nothing_is_mounted(monkeypatch, tmp_path):
    monkeypatch.setattr(completeness, "_report_path", lambda: tmp_path / "r.json")
    monkeypatch.setattr(
        completeness.paths, "download_roots", lambda: [("L", 1, tmp_path / "away")]
    )
    report = {"checked": 1, "results": [{"folder": "Show", "status": "complete"}]}
    monkeypatch.setitem(completeness._state, "report", report)
    monkeypatch.setitem(completeness._state, "running", False)
    completeness._refresh_row("Show")
    assert [r["folder"] for r in report["results"]] == ["Show"]
