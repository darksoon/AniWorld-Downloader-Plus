"""Homelab: watch list queues a series once it is out in the wanted language."""

from aniworld.web import db, watchlist

SERIES = "https://aniworld.to/anime/stream/hello-i-am-a-witch-and-my-crush-wants-me-to-make-a-love-potion"
EP1 = SERIES + "/staffel-1/episode-1"
EP2 = SERIES + "/staffel-1/episode-2"


def _fake(found):
    return lambda url, language: ("Hello, I am a Witch", "", list(found))


def test_waits_then_queues_once(monkeypatch):
    queued, pushes = [], []
    monkeypatch.setattr("aniworld.web.completeness._pace", lambda: None)
    monkeypatch.setattr("aniworld.web.autosync._default_provider", lambda: "VOE")
    monkeypatch.setattr("aniworld.web.captcha_push._send", pushes.append)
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

    # the same episode is never queued twice, a new one is
    monkeypatch.setattr(watchlist, "available_episodes", _fake([EP1, EP2]))
    res = watchlist.check_entry(watchlist.get(SERIES))
    assert res["new"] == 1 and queued[1]["episodes"] == [EP2]
    assert pushes[1].startswith("⭐")
    assert watchlist.get(SERIES)["queued_count"] == 2

    watchlist.remove(entry_id=entry["id"])
    assert watchlist.get(SERIES) is None


def test_only_episode_sites_supported():
    assert watchlist.supported(SERIES)
    assert watchlist.supported("https://s.to/serie/stream/pippi")
    assert not watchlist.supported("https://megakino.to/film/x")
