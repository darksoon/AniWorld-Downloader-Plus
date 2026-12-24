"""The release calendars of aniworld.to and s.to, with made-up answers."""

import threading

import pytest

from aniworld_plus.providers import normalize_url
from aniworld_plus.web import autosync, db, release_calendar, watchlist

DAY = "2099-01-05"
FROST = normalize_url("https://aniworld.to/anime/frost")


def raw(slug="frost", episode=3, **changes):
    return {
        "date": DAY,
        "time": "16:40",
        "title": slug.title(),
        "language_id": 1,
        "audio_lang": "de",
        "subtitle_lang": None,
        "season": 1,
        "episode": episode,
        "released": True,
        "url": f"/anime/{slug}/staffel-1/episode-{episode}",
        "cover_url": f"/media/images/channel/desktop/{slug}",
        **changes,
    }


def subbed(**changes):
    return raw(audio_lang="ja", subtitle_lang="de", language_id=3, **changes)


@pytest.fixture
def site(monkeypatch):
    looked_for = set()

    def use(aniworld=(), sto=()):
        answers = {"aniworld": {DAY: list(aniworld)}, "sto": {DAY: list(sto)}}
        monkeypatch.setattr(release_calendar, "_cache", {})
        monkeypatch.setattr(release_calendar, "_page", {})
        monkeypatch.setattr(release_calendar, "_looked_for", looked_for)
        monkeypatch.setattr(release_calendar, "_download", answers.__getitem__)

    return use


@pytest.fixture
def frost(downloads, monkeypatch):
    """A folder with episodes 1 and 2, tied to its series."""
    folder = downloads / "Frost"
    folder.mkdir()
    for number in (1, 2):
        (folder / f"Frost S01E0{number}.mkv").write_bytes(b"x")
    db.set_folder_match("Frost", FROST, "Frost")
    held = {"languages": {"German Dub"}}
    monkeypatch.setattr(autosync, "detect_languages", lambda *a: held["languages"])
    monkeypatch.setenv("ANIWORLD_ENABLE_LIBRARY", "1")
    return held


def test_languages_of_both_sites():
    def entry(name, **changes):
        return release_calendar._entry(name, raw(**changes))["language"]

    assert entry("aniworld") == "German Dub"
    assert entry("aniworld", audio_lang="zh", subtitle_lang="de") == "German Sub"
    assert entry("aniworld", audio_lang="ja", subtitle_lang="en") == "English Sub"
    assert entry("sto", language_id=2, url="/serie/x/staffel-1/episode-3") == (
        "English Dub"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "https://evil.example/anime/x/staffel-1/episode-1"},
        {"url": "/anime/x/y"},
        {"season": "1"},
        {"episode": None},
        {"episode": 9, "url": "/anime/frost/staffel-1/episode-3"},
        {"url": None},
        {"date": "2099-13-40"},
        {"title": " "},
        {"audio_lang": "fr"},
    ],
)
def test_unusable_entries_are_dropped(changes):
    assert release_calendar._entry("aniworld", raw(**changes)) is None


@pytest.mark.parametrize("url", ["/anime/frost/staffel-1", "/anime/frost"])
def test_an_episode_not_out_yet_links_to_its_season_only(url):
    entry = release_calendar._entry("aniworld", raw(url=url, released=False))
    assert entry["url"] == FROST + "/staffel-1/episode-3"
    assert entry["series_url"] == FROST


def test_a_folder_matched_by_the_check_counts(downloads):
    from aniworld_plus.web.completeness import _cache_key

    (downloads / "Frost").mkdir()
    with db.session() as conn:
        conn.execute(
            "INSERT INTO completeness_match_cache (folder_key, series_url, "
            "matched_title) VALUES (?, ?, 'Frost')",
            (_cache_key("Frost", "aniworld"), FROST),
        )
    assert list(release_calendar.library_copies({FROST})) == [FROST]


def test_a_foreign_cover_and_midnight_are_left_out():
    entry = release_calendar._entry(
        "aniworld", raw(time="00:00", cover_url="//evil.example/x.png")
    )
    assert entry["cover"] == "" and entry["time"] is None


def test_the_page_groups_languages_and_marks_the_library(client, site, frost):
    site(
        [raw(episode=2), raw(), subbed(), raw(episode=4, released=False), raw("other")]
    )
    items = client.get("/api/calendar").get_json()["items"]
    by_number = {(i["title"], i["episode"]): i for i in items}
    assert len(items) == 4
    assert by_number["Frost", 2]["status"] == "have"
    assert by_number["Frost", 3]["status"] == "missing"
    assert len(by_number["Frost", 3]["tracks"]) == 2
    assert by_number["Frost", 4]["status"] == "coming"
    assert by_number["Frost", 4]["folder"] == "Frost"
    assert by_number["Other", 3]["status"] is None
    assert by_number["Other", 3]["cover"].startswith("/api/proxy-image?url=https")


def test_an_episode_out_in_another_language_only_is_still_coming(client, site, frost):
    site([subbed()])
    assert client.get("/api/calendar").get_json()["items"][0]["status"] == "coming"


def test_a_site_that_fails_is_named_and_its_last_answer_kept(monkeypatch, site):
    site([raw()])
    assert len(release_calendar.all_entries()[0]) == 1
    release_calendar._cache["aniworld"]["at"] -= 3600

    def broken(name):
        raise RuntimeError("down")

    monkeypatch.setattr(release_calendar, "_download", broken)
    entries, failed = release_calendar.all_entries()
    assert len(entries) == 1 and failed == ["aniworld"]


def test_autosync_gets_only_the_missing_released_episode(monkeypatch, site, frost):
    monkeypatch.setattr(autosync, "fetch_new_episodes", list)
    site(
        [
            raw(episode=2),
            raw(),
            raw(episode=4, released=False),
            subbed(episode=5),
            raw(url="/anime/frost/staffel-0/episode-1"),
            raw("other"),
        ]
    )
    (candidate,) = autosync.find_candidates()
    assert candidate["announced_only"] is True
    assert list(candidate["new_episodes_with_langs"]) == [
        FROST + "/staffel-1/episode-3"
    ]
    db.add_autosync_exclusion(FROST, "Frost")
    assert autosync.find_candidates() == []


def test_autosync_ignores_the_calendar_when_switched_off(monkeypatch, site, frost):
    monkeypatch.setattr(autosync, "fetch_new_episodes", list)
    monkeypatch.setenv("ANIWORLD_AUTOSYNC_CALENDAR", "0")
    site([raw()])
    assert autosync.find_candidates() == []


def test_a_folder_that_only_shares_the_name_is_not_synced(monkeypatch, site, downloads):
    monkeypatch.setattr(autosync, "fetch_new_episodes", list)
    (downloads / "Frost").mkdir()
    site([raw()])
    assert autosync.find_candidates() == []


def test_a_dub_date_is_reported_once_for_a_subbed_copy(monkeypatch, site, frost):
    pushes = []
    monkeypatch.setattr(watchlist, "_push", lambda *a: pushes.append(a[1]))
    site([raw(released=False), raw(episode=4, released=False)])

    assert release_calendar.check_dubs() == []  # the copy is dubbed already
    frost["languages"] = {"German Sub"}
    assert [e["episode"] for e in release_calendar.check_dubs()] == [3]
    assert "Staffel 1 Folge 3 am 05.01. um 16:40 Uhr" in pushes[0]
    assert release_calendar.check_dubs() == []
    assert len(pushes) == 1

    from aniworld_plus.web.views.api_notifications import _calendar_events

    (event,) = _calendar_events()
    assert event["kind"] == "calendar" and event["params"]["date"] == "05.01."


def test_a_muted_series_stays_quiet(monkeypatch, site, frost):
    from aniworld_plus.web import notify_prefs

    monkeypatch.setattr(notify_prefs, "is_on", lambda url: False)
    frost["languages"] = {"German Sub"}
    site([raw(released=False)])
    assert release_calendar.check_dubs() == []


def test_a_watched_series_is_checked_once_its_dub_is_out(monkeypatch, site):
    started = []
    monkeypatch.setattr(watchlist, "start_check", started.append)
    entry = watchlist.add(FROST, title="Frost")
    site([raw(released=False)])
    monkeypatch.setattr(watchlist, "_push", lambda *texts: None)
    release_calendar.check_dubs()
    assert started == []
    site([raw()])
    release_calendar.check_dubs()
    release_calendar.check_dubs()
    assert started == [entry["id"]], "once per episode, not on every round"
    watchlist.remove(entry_id=entry["id"])


def test_the_page_and_its_nav_entry(client):
    assert b"calList" in client.get("/calendar").data
    assert b'data-page="calendar"' in client.get("/").data


@pytest.mark.parametrize(
    "site_name, field", [("aniworld", "audio_lang"), ("sto", "language_id")]
)
def test_one_broken_entry_does_not_lose_the_others(site, site_name, field):
    good = raw(url="/serie/x/staffel-1/episode-3") if site_name == "sto" else raw()
    site(**{site_name: [raw(**{field: ["de"]}), good]})
    entries, failed = release_calendar.all_entries()
    assert len(entries) == 1 and failed == []


def test_a_loosely_matched_folder_gets_nothing_from_the_calendar(site, downloads):
    folder = downloads / "Girl Senpai"
    folder.mkdir()
    (folder / "Girl Senpai S01E01.mkv").write_bytes(b"x")
    from aniworld_plus.web.completeness import _cache_key

    db.completeness_store_match(
        _cache_key("Girl Senpai", "aniworld"), FROST, "Dream of Girl Senpai"
    )
    site([raw(title="Dream of Girl Senpai")])
    assert release_calendar.library_copies({FROST})
    assert release_calendar.missed_releases() == []


def test_the_folder_with_the_gap_is_kept(downloads, monkeypatch):
    from aniworld_plus.web.autosync import _keep_in_folder

    monkeypatch.setenv("ANIWORLD_REUSE_EXISTING_FOLDER", "0")
    for name in ("Frost", "Frosty Days"):
        (downloads / name).mkdir()
    _keep_in_folder(downloads / "Frosty Days", FROST, "Frost")
    assert db.get_folder_match("Frosty Days") is None
    _keep_in_folder(downloads / "Frost", FROST, "Frost")
    assert db.get_folder_match("Frost")["series_url"] == FROST


def test_an_ignored_episode_is_never_announced(monkeypatch):
    from aniworld_plus.web import ignored_episodes

    urls = [f"{FROST}/staffel-1/episode-{n}" for n in (3, 4)]
    season = type("Season", (), {"__init__": lambda self, url: None, "episodes": []})
    episode = type("Episode", (), {"__init__": lambda self, url, season: None})
    provider = type("P", (), {"season_cls": season, "episode_cls": episode})
    monkeypatch.setattr(autosync, "resolve_provider", lambda url: provider)
    monkeypatch.setattr(autosync, "episode_is_downloaded", lambda *a, **k: False)
    monkeypatch.setattr(ignored_episodes, "load", lambda: {normalize_url(urls[0])})
    assert autosync._announced_episodes(urls, set()) == urls[1:]


def test_an_old_page_is_shown_at_once_and_rebuilt_behind_it(monkeypatch, site):
    site(aniworld=[raw(episode=3)])
    assert release_calendar.overview()["refreshing"] is False

    # The site has more by now and takes its time to say so
    release_calendar._page["at"] -= release_calendar.PAGE_SECONDS + 1
    release_calendar._cache.clear()
    gate = threading.Event()

    def slow(name):
        assert gate.wait(10)
        rows = [raw(episode=3), raw(episode=4)] if name == "aniworld" else []
        return {"2026-12-23": rows}

    monkeypatch.setattr(release_calendar, "_download", slow)
    for _ in range(2):  # a second visitor starts no second build
        old = release_calendar.overview()
        assert old["refreshing"] is True
        assert [item["episode"] for item in old["items"]] == [3]
    gate.set()
    with release_calendar._page_lock:  # free once the build is through
        pass
    new = release_calendar.overview()
    assert new["refreshing"] is False
    assert [item["episode"] for item in new["items"]] == [3, 4]


def test_a_failed_rebuild_keeps_the_page_and_frees_the_lock(monkeypatch, site):
    site(aniworld=[raw()])
    release_calendar.overview()
    release_calendar._page["at"] -= release_calendar.PAGE_SECONDS + 1

    def broken():
        raise OSError("gone")

    monkeypatch.setattr(release_calendar, "all_entries", broken)
    for _ in range(2):
        assert len(release_calendar.overview()["items"]) == 1
        assert release_calendar._page_lock.acquire(timeout=10)
        release_calendar._page_lock.release()


def test_the_held_page_is_not_changed_by_a_visitor(client, site):
    site(aniworld=[raw()])
    first = client.get("/api/calendar").get_json()
    second = client.get("/api/calendar").get_json()
    assert first == second


def test_switching_the_library_off_does_not_show_the_held_marks(
    monkeypatch, site, frost
):
    site(aniworld=[raw()])
    assert release_calendar.overview()["items"][0]["mine"] is True
    monkeypatch.setenv("ANIWORLD_ENABLE_LIBRARY", "0")
    assert release_calendar.overview()["items"][0]["mine"] is False
