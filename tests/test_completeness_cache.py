"""Caching for the library completeness check (issue #405).

The fresh_db fixture (conftest) gives each test an empty database with the
cache tables, and no_network blocks real requests, so the search and provider
calls below are all stubbed.
"""

from types import SimpleNamespace

import pytest

from aniworld.web import completeness, db


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    monkeypatch.setattr(completeness, "_REQUEST_INTERVAL", 0)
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


def test_no_match_is_not_cached(monkeypatch):
    monkeypatch.setattr(
        completeness, "search_query", lambda kw: [{"title": "Other", "url": "u"}]
    )
    monkeypatch.setattr(completeness, "normalize_url", lambda u: u)

    url, _t, reason = completeness._match_series_url("Bunny Girl Senpai")
    assert url is None and reason == "no-match"
    assert db.completeness_cached_match("Bunny Girl Senpai") is None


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
    t1, m1 = completeness._coverage(url, have={(1, 1)})
    t2, m2 = completeness._coverage(url, have={(1, 1)})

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
    )  # fresh
    assert db.completeness_cached_coverage("u", "sig", None) == (
        5,
        ["m1", "m2"],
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
    assert db.completeness_cached_coverage("u2", "sigA", 999) == (1, [])
    assert db.completeness_cached_coverage("u2", "sigB", 999) == (2, [])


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
    assert db.completeness_cached_coverage("u3", "new", 999) == (2, [])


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
    assert completeness._coverage(url, have=set()) == (0, [])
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
