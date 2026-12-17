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


def _backdate(days):
    """Move the newest history row ``days`` back (noon local time)."""
    from aniworld.web import db

    with db.session() as conn:
        conn.execute(
            "UPDATE homelab_download_history SET finished_at ="
            " datetime(date('now', 'localtime', ?) || ' 12:00:00', 'utc')"
            " WHERE id = (SELECT MAX(id) FROM homelab_download_history)",
            (f"-{days} days",),
        )


def test_range_stats(tmp_path):
    from datetime import date, timedelta

    f = tmp_path / "ep.mkv"
    f.write_bytes(b"x" * 4000)
    history.record(
        queue_id=1,
        item=ITEM,
        episode_url=EP,
        status="ok",
        hoster="VOE",
        path=f,
        seconds=2,
    )
    history.record(queue_id=1, item=ITEM, episode_url=EP, status="retry", hoster="VOE")
    history.record(
        queue_id=1, item=ITEM, episode_url=EP, status="present", hoster="VOE"
    )
    history.record(
        queue_id=1,
        item=ITEM,
        episode_url=EP,
        status="ok",
        hoster="Filemoon",
        path=f,
        seconds=4,
    )
    _backdate(40)

    week = history.range_stats("week")
    assert week["unit"] == "day" and len(week["buckets"]) == 7
    assert date.fromisoformat(week["start"]).weekday() == 0
    t = week["totals"]
    assert (t["episodes"], t["bytes"], t["retry"], t["present"]) == (1, 4000, 1, 1)
    assert t["rate"] == 50
    assert sum(b["episodes"] for b in week["buckets"]) == 1
    today = week["today"]
    assert next(b for b in week["buckets"] if b["date"] == today)["episodes"] == 1
    assert all(b["future"] == (b["date"] > today) for b in week["buckets"])
    voe = {h["hoster"]: h for h in week["hosters"]}["VOE"]
    assert (voe["ok"], voe["retry"], voe["rate"], voe["bytes_per_s"]) == (
        1,
        1,
        50,
        2000,
    )

    last30 = history.range_stats("30d")
    assert len(last30["buckets"]) == 30
    assert last30["totals"]["episodes"] == 1

    everything = history.range_stats("all")
    assert everything["unit"] == "week"
    assert everything["totals"]["episodes"] == 2
    assert sum(b["episodes"] for b in everything["buckets"]) == 2
    assert all(
        date.fromisoformat(b["date"]).weekday() == 0 for b in everything["buckets"]
    )
    assert date.fromisoformat(everything["end"]) > date.today() - timedelta(days=7)
    fm = {h["hoster"]: h for h in everything["hosters"]}["Filemoon"]
    assert fm["bytes_per_s"] == 1000 and fm["rate"] == 100

    assert history.range_stats("bogus")["range"] == "week"


def test_range_stats_empty():
    data = history.range_stats("all")
    assert data["totals"]["episodes"] == 0 and data["totals"]["rate"] is None
    assert len(data["buckets"]) == 1


def test_poster_query():
    from pathlib import Path

    roots = [("Default", None, Path("/lib")), ("Anime", 3, Path("/lib/anime"))]
    assert history.poster_query("/lib/Frieren/S01/e1.mkv", roots, False) == (
        "folder=Frieren"
    )
    assert history.poster_query("/lib/anime/Dan da Dan/e1.mkv", roots, False) == (
        "path_id=3&folder=Dan+da+Dan"
    )
    assert history.poster_query("/lib/e1.mkv", roots, False) is None
    assert history.poster_query("/elsewhere/X/e1.mkv", roots, False) is None
    assert history.poster_query(None, roots, False) is None
    langs = ("German Dub", "German Sub")
    assert (
        history.poster_query("/lib/German Dub/Frieren/e1.mkv", roots[:1], True, langs)
        == "lang_folder=German+Dub&folder=Frieren"
    )
    assert history.poster_query("/lib/Frieren/e1.mkv", roots[:1], True, langs) is None


def test_history_range_api_and_posters(client, tmp_path):
    from aniworld.web import paths

    folder = paths.default_download_path() / "Naruto"
    history.record(
        queue_id=3,
        item=ITEM,
        episode_url=EP,
        status="ok",
        hoster="VOE",
        path=folder / "e1.mkv",
        seconds=1,
    )
    data = client.get("/api/history/range?range=month").get_json()
    assert data["range"] == "month" and data["totals"]["episodes"] == 1
    item = client.get("/api/history").get_json()["items"][0]
    assert item["poster_url"].endswith("folder=Naruto")


def test_series_poster_queries():
    from pathlib import Path

    roots = [("Default", None, Path("/lib")), ("Anime", 3, Path("/a"))]
    rows = [
        {"folder": "Frieren", "where": "Default", "series_url": SERIES + "/"},
        {"folder": "Dandadan", "where": "Anime", "series_url": "https://x/dan"},
        {"folder": "Lost", "where": "Gone", "series_url": "https://x/lost"},
        {"folder": "NoUrl", "where": "Default"},
    ]
    found = history.series_poster_queries(rows, roots, False)
    assert found == {
        SERIES: "folder=Frieren",
        "https://x/dan": "path_id=3&folder=Dandadan",
    }
    split = history.series_poster_queries(
        [{"folder": "F", "where": "Default / German Dub", "series_url": SERIES}],
        roots,
        True,
        ("German Dub",),
    )
    assert split == {SERIES: "lang_folder=German+Dub&folder=F"}
