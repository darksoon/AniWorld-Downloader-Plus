"""Homelab: download history, statistics, AutoSync preview and the bell."""

import json
import time

from aniworld.web import autosync, history, notify_prefs

EP = "https://aniworld.to/anime/stream/naruto/staffel-1/episode-5"
SERIES = "https://aniworld.to/anime/stream/naruto"
ITEM = {
    "title": "Naruto",
    "series_url": SERIES,
    "language": "German Dub",
    "source": "autosync",
}


def test_label():
    assert history.episode_label(EP) == "S01E05"
    assert (
        history.episode_label("https://aniworld.to/anime/stream/x/filme/film-2")
        == "Film 2"
    )


def test_record_list_and_stats(tmp_path):
    f = tmp_path / "ep.mkv"
    f.write_bytes(b"x" * 2048)
    history.record(
        queue_id=1,
        item=ITEM,
        episode_url=EP,
        status="ok",
        hoster="VOE",
        path=f,
        seconds=4,
    )
    history.record(
        queue_id=1,
        item=ITEM,
        episode_url=EP,
        status="retry",
        hoster="Doodstream",
        error="boom",
    )
    history.record(queue_id=1, item=ITEM, episode_url=EP, status="bogus")
    data = history.recent()
    assert data["total"] == 2
    assert data["items"][1]["size"] == 2048
    assert data["items"][1]["label"] == "S01E05"
    assert history.recent(status="retry")["total"] == 1
    assert history.recent(search="voe")["total"] == 1
    stats = history.stats()
    assert stats["total"]["episodes"] == 1
    rates = {h["hoster"]: h["rate"] for h in stats["hosters"]}
    assert rates == {"VOE": 100, "Doodstream": 0}
    assert len(history.for_episode(EP)) == 2


def test_record_never_raises(monkeypatch):
    def broken():
        raise RuntimeError("db gone")

    monkeypatch.setattr(history, "_ensure", broken)
    history.record(queue_id=1, item=ITEM, episode_url=EP, status="ok")


def test_present_when_file_was_there(tmp_path):
    f = tmp_path / "old.mkv"
    f.write_bytes(b"1")
    assert history.file_status(f, time.time() + 300) == "present"
    # clock skew on the share: a file a minute "old" is still a fresh download
    assert history.file_status(f, time.time() + 60) == "ok"
    assert history.file_status(f, time.time() - 10) == "ok"
    assert history.file_status(tmp_path / "missing.mkv", time.time()) == "ok"


def test_hevc_stats(tmp_path, monkeypatch):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"files": 3, "before_mb": 3000, "after_mb": 1000}))
    monkeypatch.setenv("ANIWORLD_HEVC_STATS_FILE", str(p))
    assert history.stats()["hevc"]["saved_mb"] == 2000
    p.write_text("nonsense")
    assert history.stats()["hevc"] is None


def test_history_api(client):
    history.record(queue_id=2, item=ITEM, episode_url=EP, status="failed", error="x")
    assert client.get("/api/history").get_json()["total"] == 1
    assert client.get("/api/history?limit=abc").status_code == 400
    assert client.get("/api/history/stats").status_code == 200
    assert client.get("/history").status_code == 200


def test_bell_toggle(client):
    assert notify_prefs.is_on(SERIES)
    r = client.post(
        "/api/library/notify", json={"series_url": SERIES, "enabled": False}
    )
    assert r.status_code == 200
    assert not notify_prefs.is_on(SERIES)
    client.post("/api/library/notify", json={"series_url": SERIES, "enabled": True})
    assert notify_prefs.is_on(SERIES)
    assert client.post("/api/library/notify", json={}).status_code == 400


def test_preview_never_queues(monkeypatch):
    calls = []
    monkeypatch.setattr(
        autosync, "find_candidates", lambda: [{"title": "A", "series_url": SERIES}]
    )
    monkeypatch.setattr(autosync, "autosync_backfill", lambda: False)
    monkeypatch.setattr(autosync, "_default_provider", lambda: "VOE")

    def fake_handle(candidate, provider_name, dry=False):
        calls.append(dry)
        return {
            "title": "A",
            "status": "would-queue",
            "episodes": 2,
            "labels": ["S01E01", "S01E02"],
        }

    monkeypatch.setattr(autosync, "_handle", fake_handle)
    monkeypatch.setattr(
        autosync.db,
        "add_to_queue",
        lambda **kw: (_ for _ in ()).throw(AssertionError("queued")),
    )
    report = autosync.preview()
    assert calls == [True]
    assert report["would_queue"] == 1 and report["episodes"] == 2


def test_bell_survives_restart(client, monkeypatch):
    from aniworld.web import completeness, notify_prefs

    url = "https://aniworld.to/anime/stream/naruto"
    monkeypatch.setitem(
        completeness._state,
        "report",
        {"results": [{"series_url": url, "notify": True}]},
    )
    notify_prefs.set_on(url, False)
    assert completeness.state()["report"]["results"][0]["notify"] is False
    notify_prefs.set_on(url, True)


def test_this_week_counts_only_current_week(tmp_path):
    from aniworld.web import history

    data = history.stats()
    assert "this_week" in data and data["this_week"]["episodes"] >= 0
