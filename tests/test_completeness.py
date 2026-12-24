"""Library completeness check (issue #405).

The network and provider resolution are stubbed; these tests cover the folder
matching, the search-keyword cleanup and the report assembly, not aniworld.to.
"""

from types import SimpleNamespace

import pytest

from aniworld_plus.web import completeness


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    # The real check waits between requests and before retries; tests stub the
    # site, so they need not.
    monkeypatch.setattr(completeness, "_REQUEST_INTERVAL", 0)
    monkeypatch.setattr(completeness, "_SEARCH_INTERVAL", 0)
    monkeypatch.setattr(completeness, "_RETRY_DELAYS", (0, 0))


@pytest.mark.parametrize(
    "folder, keyword",
    [
        ("Naruto (2002) [imdbid-tt0409591]", "Naruto"),
        ("Blood Lad", "Blood Lad"),
        ("Classroom of the Elite [imdbid-tt7336038]", "Classroom of the Elite"),
        ("K-On! (2009)", "K-On!"),
    ],
)
def test_search_keyword_drops_template_decoration(folder, keyword):
    assert completeness._search_keyword(folder) == keyword


def test_match_series_url_accepts_a_folder_that_belongs_to_the_title(monkeypatch):
    monkeypatch.setattr(
        completeness,
        "search_query",
        lambda kw: [
            {"title": "Unrelated Show", "url": "https://aniworld.to/anime/stream/nope"},
            {"title": "Blood Lad", "url": "https://aniworld.to/anime/stream/blood-lad"},
        ],
    )
    monkeypatch.setattr(completeness, "normalize_url", lambda url: url)

    url, title, reason = completeness._match_series_url("Blood Lad (2013) [imdbid-x]")
    assert url == "https://aniworld.to/anime/stream/blood-lad"
    assert title == "Blood Lad"
    assert reason is None


def test_match_series_url_accepts_a_unique_title_containing_the_folder(monkeypatch):
    # The folder uses the short name; the catalogue carries the full title.
    monkeypatch.setattr(
        completeness,
        "search_query",
        lambda kw: [
            {
                "title": "Rascal Does Not Dream of Bunny Girl Senpai",
                "url": "https://aniworld.to/anime/stream/rascal",
            }
        ],
    )
    monkeypatch.setattr(completeness, "normalize_url", lambda url: url)
    url, _title, reason = completeness._match_series_url("Bunny Girl Senpai")
    assert url == "https://aniworld.to/anime/stream/rascal"
    assert reason is None


def test_match_series_url_rejects_an_ambiguous_containing_title(monkeypatch):
    monkeypatch.setattr(
        completeness,
        "search_query",
        lambda kw: [
            {"title": "Rascal Does Not Dream of Bunny Girl Senpai", "url": "a"},
            {"title": "Bunny Girl Senpai: The Movie", "url": "b"},
        ],
    )
    url, _title, reason = completeness._match_series_url("Bunny Girl Senpai")
    assert url is None
    assert reason == "no-match"


def test_match_series_url_reports_no_match_when_titles_differ(monkeypatch):
    monkeypatch.setattr(
        completeness,
        "search_query",
        lambda kw: [{"title": "Something Else Entirely", "url": "x"}],
    )
    url, _title, reason = completeness._match_series_url("Bunny Girl Senpai")
    assert url is None
    assert reason == "no-match"


@pytest.mark.parametrize(
    "folder, title",
    [
        (
            "And You Thought There Is Never a Girl Online_",
            "And you thought there is never a girl online?",
        ),
        (
            "Arifureta - From Commonplace to World's Strongest",
            "Arifureta: From Commonplace to World's Strongest",
        ),
        (
            "Danmachi; Is It Wrong to Try to Pick Up Girls in a Dungeon",
            "Danmachi: Is It Wrong to Try to Pick Up Girls in a Dungeon?",
        ),
        ("Dagashi.Kashi", "Dagashi Kashi"),
        ("Don\u2019t Toy With Me, Miss Nagatoro", "Don't Toy With Me, Miss Nagatoro"),
    ],
)
def test_match_series_url_ignores_punctuation_other_tools_change(
    monkeypatch, folder, title
):
    monkeypatch.setattr(
        completeness, "search_query", lambda kw: [{"title": title, "url": "u"}]
    )
    monkeypatch.setattr(completeness, "normalize_url", lambda url: url)
    url, matched, reason = completeness._match_series_url(folder)
    assert (url, matched, reason) == ("u", title, None)


def test_search_keywords_try_separators_and_the_head():
    assert completeness._search_keywords("Danmachi; Is It Wrong") == [
        "Danmachi; Is It Wrong",
        "Danmachi Is It Wrong",
        "Danmachi",
    ]
    assert completeness._search_keywords("Dagashi.Kashi") == [
        "Dagashi.Kashi",
        "Dagashi Kashi",
    ]
    assert completeness._search_keywords("Blood Lad (2013)") == ["Blood Lad"]


def test_match_series_url_falls_back_to_the_next_keyword(monkeypatch):
    seen = []

    def search(kw):
        seen.append(kw)
        return [{"title": "Dagashi Kashi", "url": "u"}] if kw == "Dagashi Kashi" else []

    monkeypatch.setattr(completeness, "search_query", search)
    monkeypatch.setattr(completeness, "normalize_url", lambda url: url)
    assert completeness._match_series_url("Dagashi.Kashi")[0] == "u"
    assert seen == ["Dagashi.Kashi", "Dagashi Kashi"]


def test_search_is_retried_after_a_failure(monkeypatch):
    calls = []

    def flaky(kw):
        calls.append(kw)
        if len(calls) < 3:
            raise RuntimeError("refused")
        return [{"title": "Blood Lad", "url": "u"}]

    monkeypatch.setattr(completeness, "search_query", flaky)
    monkeypatch.setattr(completeness, "normalize_url", lambda url: url)
    assert completeness._match_series_url("Blood Lad")[0] == "u"
    assert len(calls) == 3


def test_mark_started_reports_running_before_the_thread_does():
    completeness._state.update(running=False, report={"old": True}, progress=None)
    completeness.mark_started()
    assert completeness.state()["running"] is True
    completeness._state["running"] = False


def test_match_series_url_reports_search_failure(monkeypatch):
    def boom(_kw):
        raise RuntimeError("network down")

    monkeypatch.setattr(completeness, "search_query", boom)
    url, _title, reason = completeness._match_series_url("Blood Lad")
    assert url is None
    assert reason == "search-failed"


def _season(urls):
    return SimpleNamespace(episodes=[SimpleNamespace(url=u) for u in urls])


def test_coverage_counts_missing_episodes(monkeypatch):
    series = SimpleNamespace(seasons=[_season(["s1e1", "s1e2", "s1e3"])])
    monkeypatch.setattr(
        completeness,
        "resolve_provider",
        lambda url: SimpleNamespace(series_cls=lambda url: series),
    )
    # Pretend the first two episodes are already on disk.
    monkeypatch.setattr(
        completeness,
        "downloaded_episode_owners",
        lambda episodes, have, strict=False: {0: "s1e1", 1: "s1e2"},
    )

    total, missing, _ = completeness._coverage(
        "https://aniworld.to/anime/stream/x", have=set()
    )
    assert total == 3
    assert missing == {"s1e3": None}


def test_coverage_keeps_the_languages_each_missing_episode_is_out_in(monkeypatch):
    season = _season(["e10", "e11", "e12"])
    season.episode_languages = {
        "e10": ("German Dub", "German Sub"),
        "e11": ("German Sub", "English Sub"),
        "e12": (),
    }
    series = SimpleNamespace(seasons=[season])
    monkeypatch.setattr(
        completeness,
        "resolve_provider",
        lambda url: SimpleNamespace(series_cls=lambda url: series),
    )
    monkeypatch.setattr(
        completeness,
        "downloaded_episode_owners",
        lambda episodes, have, strict=False: {},
    )
    _total, missing, _ = completeness._coverage(
        "https://aniworld.to/anime/stream/y", set()
    )
    assert missing == {
        "e10": ["German Dub", "German Sub"],
        "e11": ["German Sub", "English Sub"],
        "e12": [],
    }


def test_split_by_language_holds_back_a_dub_that_is_not_out_yet():
    missing = {
        "e10": ["German Dub", "German Sub"],
        "e11": ["German Sub", "English Sub"],
        "e12": [],
        "e13": None,
    }
    loadable, waiting, unreleased = completeness.split_by_language(
        missing, {"German Dub"}
    )
    assert loadable == ["e10", "e13"]
    assert waiting == ["e11"]
    assert unreleased == ["e12"]
    # Someone who keeps the subtitled version gets e11 right away
    loadable, waiting, _ = completeness.split_by_language(missing, {"German Sub"})
    assert loadable == ["e10", "e11", "e13"] and waiting == []


def test_a_series_waiting_only_for_its_dub_counts_as_complete(monkeypatch, tmp_path):
    folder = tmp_path / "Firefly Wedding"
    folder.mkdir()
    monkeypatch.setattr(
        completeness, "episode_files_in_folder", lambda f, strict=False: {(1, 1)}
    )
    monkeypatch.setattr(
        completeness,
        "_match_series_url",
        lambda name, refresh=False, site="aniworld": (
            "https://aniworld.to/anime/stream/ff",
            name,
            None,
        ),
    )
    monkeypatch.setattr(
        completeness,
        "_coverage",
        lambda url, have, refresh=False: (12, {"e8": ["German Sub"], "e11": []}),
    )
    monkeypatch.setattr(
        completeness, "_folder_languages", lambda folder: {"German Dub"}
    )
    row = completeness._check_folder(folder, "Default")
    assert row["status"] == "complete"
    assert (row["missing"], row["waiting"], row["unreleased"]) == (0, 1, 1)
    assert row["missing_episodes"] == []


def test_run_check_builds_a_report(monkeypatch, tmp_path):
    complete = tmp_path / "Complete Show"
    partial = tmp_path / "Partial Show"
    unknown = tmp_path / "Unknown Show"
    for folder in (complete, partial, unknown):
        folder.mkdir()

    monkeypatch.setattr(
        completeness,
        "_title_folders",
        lambda: [
            (complete, "Default", None),
            (partial, "Default", None),
            (unknown, "Default", None),
        ],
    )
    monkeypatch.setattr(
        completeness, "episode_files_in_folder", lambda folder, strict=False: {(1, 1)}
    )

    def fake_match(name, refresh=False, site="aniworld"):
        if name == "Unknown Show":
            return None, None, "no-match"
        return f"https://aniworld.to/anime/stream/{name}", name, None

    def fake_coverage(url, have, refresh=False):
        if url.endswith("Complete Show"):
            return 1, []
        return 3, ["s1e2", "s1e3"]

    monkeypatch.setattr(completeness, "_match_series_url", fake_match)
    monkeypatch.setattr(completeness, "_coverage", fake_coverage)

    report = completeness.run_check()
    assert report["checked"] == 3
    assert report["complete"] == 1
    assert report["incomplete"] == 1
    assert report["unmatched"] == 1
    assert report["missing_episodes"] == 2

    by_folder = {row["folder"]: row for row in report["results"]}
    assert by_folder["Complete Show"]["status"] == "complete"
    assert by_folder["Partial Show"]["missing"] == 2
    assert by_folder["Unknown Show"]["status"] == "no-match"


def test_run_check_leaves_out_folders_without_episode_files(monkeypatch, tmp_path):
    show, empty = tmp_path / "Blood Lad", tmp_path / "incomplete"
    show.mkdir()
    empty.mkdir()
    monkeypatch.setattr(
        completeness,
        "_title_folders",
        lambda: [(show, "Default", None), (empty, "Default", None)],
    )
    monkeypatch.setattr(
        completeness,
        "episode_files_in_folder",
        lambda folder, strict=False: {(1, 1)} if folder == show else {},
    )
    monkeypatch.setitem(completeness._state, "report", {"results": []})
    searched = []
    monkeypatch.setattr(
        completeness,
        "_match_series_url",
        lambda name, refresh=False, site="aniworld": (
            searched.append(name) or ("u", name, None)
        ),
    )
    monkeypatch.setattr(
        completeness, "_coverage", lambda url, have, refresh=False: (1, [])
    )
    report = completeness.run_check()
    assert [r["folder"] for r in report["results"]] == ["Blood Lad"]
    assert searched == ["Blood Lad"]


def test_check_endpoint_refuses_a_request_not_sent_as_json(client, monkeypatch):
    started = []
    monkeypatch.setattr(completeness, "run_check", lambda **kw: started.append(kw))
    # What a cross-site form can send: no body, no JSON content type.
    response = client.post("/api/library/check")
    assert response.status_code == 415
    assert started == []


def test_check_endpoint_starts_a_run_and_reports_running(client, monkeypatch):
    import threading

    gate = threading.Event()
    monkeypatch.setattr(completeness, "run_check", lambda **kw: gate.wait(5))
    try:
        response = client.post("/api/library/check", json={})
        assert response.status_code == 200
        assert client.get("/api/library/check/status").get_json()["running"] is True
        second = client.post("/api/library/check", json={})
        assert second.status_code == 409
    finally:
        gate.set()
        completeness._state["running"] = False


def test_a_missing_film_alone_leaves_the_series_complete(monkeypatch, tmp_path):
    folder = tmp_path / "Blood Lad"
    folder.mkdir()
    base = "https://aniworld.to/anime/stream/blood-lad"
    monkeypatch.setattr(
        completeness, "episode_files_in_folder", lambda f, strict=False: {(1, 1)}
    )
    monkeypatch.setattr(
        completeness,
        "_match_series_url",
        lambda name, refresh=False, site="aniworld": (base, name, None),
    )
    monkeypatch.setattr(
        completeness,
        "_coverage",
        lambda url, have, refresh=False: (
            12,
            {f"{base}/filme/film-1": None, f"{base}/staffel-1/episode-10": None},
        ),
    )
    monkeypatch.setattr(
        completeness, "_folder_languages", lambda folder: {"German Dub"}
    )
    row = completeness._check_folder(folder, "Default")
    assert row["missing_episodes"] == [f"{base}/staffel-1/episode-10"]
    assert row["extras"] == [f"{base}/filme/film-1"]
    assert row["missing"] == 1

    monkeypatch.setattr(
        completeness,
        "_coverage",
        lambda url, have, refresh=False: (12, {f"{base}/filme/film-1": None}),
    )
    row = completeness._check_folder(folder, "Default")
    assert row["status"] == "complete"
    assert row["extras"] == [f"{base}/filme/film-1"]


# ---------------------------------------------------------------------------
# s.to libraries
# ---------------------------------------------------------------------------
def test_an_sto_folder_is_searched_on_sto_not_aniworld(monkeypatch):
    seen = []

    def fake_site_search(site, keyword):
        seen.append((site, keyword))
        return [{"title": "MobLand", "url": "https://serienstream.to/serie/mobland"}]

    monkeypatch.setattr(completeness, "_site_search", fake_site_search)
    monkeypatch.setattr(
        completeness, "search_query", lambda kw: pytest.fail("aniworld searched")
    )
    monkeypatch.setattr(
        completeness.catalog,
        "exact_match",
        lambda names: pytest.fail("aniworld catalogue used"),
    )
    monkeypatch.setattr(completeness, "normalize_url", lambda url: url)

    url, title, reason = completeness._match_series_url("MobLand", site="sto")
    assert (url, title, reason) == (
        "https://serienstream.to/serie/mobland",
        "MobLand",
        None,
    )
    assert seen[0] == ("sto", "MobLand")


def test_numbered_episode_languages_are_turned_into_urls():
    # s.to lists languages by the episode number within the season
    season = SimpleNamespace(episode_languages={1: ("German Dub",), 2: ()})
    episodes = [
        SimpleNamespace(url="https://s/e1", season_episode_number=1),
        SimpleNamespace(url="https://s/e2", season_episode_number=2),
        SimpleNamespace(url="https://s/e3", season_episode_number=3),
    ]
    assert completeness._episode_languages(season, episodes) == {
        "https://s/e1": ("German Dub",),
        "https://s/e2": (),
    }


def test_url_keyed_episode_languages_pass_through():
    season = SimpleNamespace(episode_languages={"https://a/e1": ("German Sub",)})
    assert completeness._episode_languages(season, []) == {
        "https://a/e1": ("German Sub",)
    }


def test_folders_are_checked_against_the_site_of_their_library(monkeypatch, tmp_path):
    anime, tv, films = tmp_path / "anime", tmp_path / "tv", tmp_path / "films"
    for root in (anime, tv, films):
        (root / "Show").mkdir(parents=True)
    monkeypatch.setattr(
        completeness.paths,
        "download_roots",
        lambda: [("Anime", 1, anime), ("Serien", 2, tv), ("Filme", 3, films)],
    )
    monkeypatch.setattr(
        completeness.db,
        "get_custom_paths",
        lambda: [
            {"id": 1, "default_sites": "aniworld"},
            {"id": 2, "default_sites": "sto"},
            {"id": 3, "default_sites": ""},
        ],
    )
    assert [root[1] for root in completeness._check_roots()] == [1, 2]
    assert completeness._folder_site(anime / "Show") == "aniworld"
    assert completeness._folder_site(tv / "Show") == "sto"


def test_sto_search_asks_for_a_limited_number_of_results(monkeypatch):
    from aniworld_plus.web import sitesearch

    calls = []

    def fake_query(keyword, limit=None):
        calls.append(limit)
        return [{"title": "MobLand", "link": "/serie/mobland"}]

    monkeypatch.setitem(sitesearch.SITE_SEARCH, "sto", fake_query)
    hits = completeness._site_search("sto", "MobLand")
    assert calls == [completeness._SITE_SEARCH_LIMIT]
    assert hits and hits[0]["title"] == "MobLand"


@pytest.mark.parametrize("folder", ["ES - Welcome to Derry", "IT: Welcome to Derry"])
def test_a_short_head_is_never_searched(folder):
    assert all(len(kw) > 2 for kw in completeness._search_keywords(folder))


def test_the_same_folder_name_is_cached_apart_per_site(monkeypatch, tmp_path):
    from aniworld_plus.web import db

    stored = {}
    monkeypatch.setattr(db, "get_folder_match", lambda name: None)
    monkeypatch.setattr(db, "completeness_cached_match", lambda key: stored.get(key))
    monkeypatch.setattr(
        db,
        "completeness_store_match",
        lambda key, url, title: stored.__setitem__(
            key, {"series_url": url, "matched_title": title}
        ),
    )
    monkeypatch.setattr(db, "completeness_recent_miss", lambda key, ttl: False)
    monkeypatch.setattr(db, "completeness_store_miss", lambda key: None)
    monkeypatch.setattr(completeness.catalog, "exact_match", lambda names: None)
    monkeypatch.setattr(completeness, "normalize_url", lambda url: url)
    monkeypatch.setattr(
        completeness,
        "search_query",
        lambda kw: [
            {"title": "Monster", "url": "https://aniworld.to/anime/stream/monster"}
        ],
    )
    monkeypatch.setattr(
        completeness,
        "_site_search",
        lambda site, kw: [
            {"title": "Monster", "url": "https://serienstream.to/serie/monster"}
        ],
    )
    assert completeness._match_series_url("Monster")[0].startswith(
        "https://aniworld.to"
    )
    assert completeness._match_series_url("Monster", site="sto")[0].startswith(
        "https://serienstream.to"
    )
    # and the anime entry is still the anime one
    assert completeness._match_series_url("Monster")[0].startswith(
        "https://aniworld.to"
    )


def test_an_exact_title_beats_a_decorated_one():
    results = [
        {"title": "The Office", "url": "us"},
        {"title": "The Office (US)", "url": "us-decorated"},
    ]
    assert completeness._pick("The Office", results) == ("The Office", "us")


def test_two_equally_good_titles_are_too_vague():
    results = [
        {"title": "The Office (US)", "url": "a"},
        {"title": "The Office (UK)", "url": "b"},
    ]
    assert completeness._pick("The Office", results) is None


def test_a_library_on_two_sites_lists_both_in_its_order(monkeypatch):
    monkeypatch.setattr(
        completeness.db,
        "get_custom_paths",
        lambda: [{"id": 7, "default_sites": "sto, aniworld"}],
    )
    assert completeness.sites_for_path(7) == ["sto", "aniworld"]
    assert completeness.sites_for_path(None) == ["aniworld"]


def test_no_anime_library_means_every_root_is_checked(monkeypatch, tmp_path):
    roots = [
        ("Default", None, tmp_path),
        ("Anime", 1, tmp_path),
        ("Serien", 2, tmp_path),
    ]
    monkeypatch.setattr(completeness.paths, "download_roots", lambda: roots)
    monkeypatch.setattr(
        completeness.db,
        "get_custom_paths",
        lambda: [{"id": 1, "default_sites": ""}, {"id": 2, "default_sites": "sto"}],
    )
    assert completeness._check_roots() == roots


def test_a_library_that_is_not_mounted_keeps_its_rows(monkeypatch, tmp_path):
    from aniworld_plus.web import db

    db.add_custom_path("NAS", str(tmp_path / "not-mounted"))
    show = tmp_path / "downloads" / "Local Show"
    show.mkdir(parents=True, exist_ok=True)
    previous = {
        "results": [
            {"folder": "Old Local", "where": "Default", "status": "complete"},
            {
                "folder": "Far Show",
                "where": "NAS",
                "status": "incomplete",
                "missing": 2,
                "series_url": "u2",
                "missing_episodes": ["a", "b"],
            },
            {"folder": "Lang Show", "where": "NAS / german-dub", "status": "complete"},
        ]
    }
    monkeypatch.setattr(
        completeness,
        "_state",
        {"running": False, "progress": None, "report": previous},
    )
    monkeypatch.setattr(
        completeness, "_title_folders", lambda: [(show, "Default", None)]
    )
    monkeypatch.setattr(
        completeness, "episode_files_in_folder", lambda folder, strict=False: {(1, 1)}
    )
    monkeypatch.setattr(
        completeness,
        "_match_series_url",
        lambda name, refresh=False, site="aniworld": ("u", name, None),
    )
    monkeypatch.setattr(
        completeness, "_coverage", lambda url, have, refresh=False: (1, [])
    )
    monkeypatch.setattr(completeness, "auto_repair", lambda rows: None)

    report = completeness.run_check()
    by_folder = {row["folder"]: row for row in report["results"]}
    assert set(by_folder) == {"Local Show", "Far Show", "Lang Show"}
    assert by_folder["Far Show"]["unavailable"] is True
    assert report["unavailable_roots"] == ["NAS"]
    assert report["kept_rows"] == 2
    assert report["missing_episodes"] == 2
    # nothing is queued for a library that is not there
    assert completeness._missing_titles() == []
