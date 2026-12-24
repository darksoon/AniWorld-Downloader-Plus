"""Watch list queues a series once it is out in the wanted language."""

from aniworld_plus.web import db, watchlist

SERIES = "https://aniworld.to/anime/stream/hello-i-am-a-witch-and-my-crush-wants-me-to-make-a-love-potion"
EP1 = SERIES + "/staffel-1/episode-1"
EP2 = SERIES + "/staffel-1/episode-2"


def _fake(found):
    return lambda url, language: ("Hello, I am a Witch", "", list(found))


def test_waits_then_queues_once(monkeypatch):
    queued, pushes = [], []
    monkeypatch.setattr("aniworld_plus.web.completeness._pace", lambda *a: None)
    monkeypatch.setattr("aniworld_plus.web.autosync._default_provider", lambda: "VOE")
    monkeypatch.setattr("aniworld_plus.web.telegram.send", pushes.append)
    monkeypatch.setenv("ANIWORLD_UI_LANGUAGE", "de")
    monkeypatch.setattr(db, "add_to_queue", lambda **kw: queued.append(kw) or 7)
    monkeypatch.setattr(db, "active_episode_urls", lambda *a, **k: set())

    entry = watchlist.add(SERIES, title="Witch")
    assert watchlist.get(SERIES)["language"] == "German Dub"

    monkeypatch.setattr(watchlist, "available_episodes", _fake([]))
    assert watchlist.check_entry(watchlist.get(SERIES))["new"] == 0
    assert not queued and not pushes

    monkeypatch.setattr(watchlist, "available_episodes", _fake([EP1]))
    assert watchlist.check_entry(watchlist.get(SERIES))["new"] == 1
    assert queued[0]["episodes"] == [EP1] and queued[0]["source"] == "watchlist"
    assert "gibt es jetzt auf Deutsch" in pushes[0]

    # an episode still waiting in the queue is not queued twice, a new one is
    from aniworld_plus.providers import normalize_url

    monkeypatch.setattr(db, "active_episode_urls", lambda *a, **k: {normalize_url(EP1)})
    monkeypatch.setattr(watchlist, "available_episodes", _fake([EP1, EP2]))
    res = watchlist.check_entry(watchlist.get(SERIES))
    assert res["new"] == 1 and queued[1]["episodes"] == [EP2]
    assert pushes[1].startswith("⭐")
    assert watchlist.get(SERIES)["queued_count"] == 2

    # a download that failed (not on disk, no longer queued) is tried again,
    # quietly: it is no news
    monkeypatch.setattr(db, "active_episode_urls", lambda *a, **k: set())
    res = watchlist.check_entry(watchlist.get(SERIES))
    assert res["new"] == 2 and queued[2]["episodes"] == [EP1, EP2]
    assert len(pushes) == 2

    watchlist.remove(entry_id=entry["id"])
    assert watchlist.get(SERIES) is None


def test_only_episode_sites_supported():
    assert watchlist.supported(SERIES)
    assert watchlist.supported("https://s.to/serie/stream/pippi")
    assert not watchlist.supported("https://megakino.to/film/x")


def test_rejects_urls_that_only_mention_a_site():
    assert not watchlist.supported("https://example.com/?aniworld.to/")
    assert not watchlist.supported("ftp://aniworld.to/anime/stream/x")


def test_language_is_always_the_german_dub(monkeypatch):
    monkeypatch.setenv("ANIWORLD_LANGUAGE", "German Sub")
    assert watchlist.add(SERIES)["language"] == "German Dub"
    watchlist.remove(series_url=SERIES)


def test_a_sub_copy_does_not_count_as_downloaded(monkeypatch):
    from aniworld_plus.web import history

    item = {
        "title": "Witch",
        "series_url": SERIES,
        "language": "German Sub",
        "source": "manual",
    }
    history.record(queue_id=1, item=item, episode_url=EP1, status="ok", hoster="VOE")
    assert watchlist._downloaded_urls(SERIES, "German Dub") == set()
    assert EP1 in watchlist._downloaded_urls(SERIES, "German Sub")


def test_removed_during_a_run_queues_nothing(monkeypatch):
    queued = []
    monkeypatch.setattr("aniworld_plus.web.completeness._pace", lambda *a: None)
    monkeypatch.setattr(db, "add_to_queue", lambda **kw: queued.append(kw) or 1)
    monkeypatch.setattr(watchlist, "available_episodes", _fake([EP1]))
    entry = watchlist.add(SERIES)
    watchlist.remove(entry_id=entry["id"])
    assert watchlist.check_entry(entry).get("removed") is True
    assert not queued


def test_old_links_to_the_watch_list_lead_to_its_tab(client):
    page = client.get("/watchlist")
    assert page.status_code == 302
    assert page.headers["Location"].endswith("/improve#waiting")
