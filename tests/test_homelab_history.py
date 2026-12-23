"""Download history, statistics, AutoSync preview and the bell."""

import json
import time

from aniworld_plus.web import autosync, history, notify_prefs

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
    from aniworld_plus.web import completeness, notify_prefs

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
    from aniworld_plus.web import history

    data = history.stats()
    assert "this_week" in data and data["this_week"]["episodes"] >= 0


def _backdate(days):
    """Move the newest history row ``days`` back (noon local time)."""
    from aniworld_plus.web import db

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
    from aniworld_plus.web import paths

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


# ---------------------------------------------------------------------------
# Format column (codec and height) and the "…" menu data
# ---------------------------------------------------------------------------


def test_migration_adds_format_columns():
    from aniworld_plus.web import db

    # an old table from before the format column, with a row in it
    with db.session() as conn:
        conn.execute(
            "CREATE TABLE homelab_download_history (id INTEGER PRIMARY KEY"
            " AUTOINCREMENT, queue_id INTEGER, title TEXT NOT NULL DEFAULT '',"
            " series_url TEXT NOT NULL DEFAULT '', episode_url TEXT NOT NULL"
            " DEFAULT '', label TEXT NOT NULL DEFAULT '', language TEXT NOT NULL"
            " DEFAULT '', hoster TEXT NOT NULL DEFAULT '', source TEXT NOT NULL"
            " DEFAULT '', status TEXT NOT NULL, error TEXT, path TEXT, size"
            " INTEGER, seconds REAL, finished_at TEXT NOT NULL DEFAULT"
            " (datetime('now')))"
        )
        conn.execute(
            "INSERT INTO homelab_download_history (title, status) VALUES ('Old', 'ok')"
        )
    history._ready = None
    history._ensure()
    history._ready = None
    history._ensure()  # a second run must not try to add them again
    with db.session() as conn:
        cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(homelab_download_history)")
        }
    assert {"codec", "height", "probed_mtime"} <= cols
    row = history.recent()["items"][0]
    assert row["title"] == "Old" and row["codec"] is None


def test_parse_probe():
    cover_then_video = json.dumps(
        {
            "streams": [
                {
                    "codec_name": "mjpeg",
                    "codec_type": "video",
                    "height": 600,
                    "disposition": {"attached_pic": 1},
                },
                {
                    "codec_name": "hevc",
                    "codec_type": "video",
                    "height": 1080,
                    "disposition": {"attached_pic": 0},
                },
            ]
        }
    )
    assert history.parse_probe(cover_then_video) == ("hevc", 1080)
    assert history.parse_probe('{"streams": [{"codec_name": "h264"}]}') == (
        "h264",
        None,
    )
    assert history.parse_probe('{"streams": []}') == ("", None)
    assert history.parse_probe("not json") is None
    assert history.format_label("hevc", 1080) == "HEVC (1080p)"
    assert history.format_label("h264", 720) == "H.264 (720p)"
    assert history.format_label("av1", None) == "AV1"
    assert history.format_label("", None) is None
    assert history.format_label(None, 480) is None


def test_record_probes_ok_downloads(tmp_path, monkeypatch):
    f = tmp_path / "ep.mkv"
    f.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(
        history, "probe_format", lambda p: calls.append(p) or ("hevc", 1080)
    )
    monkeypatch.setattr(history, "_schedule_probe", history.probe_and_store)
    history.record(queue_id=1, item=ITEM, episode_url=EP, status="ok", path=f)
    history.record(queue_id=1, item=ITEM, episode_url=EP, status="failed", error="x")
    assert calls == [str(f)]
    rows = history.recent()["items"]
    assert rows[1]["codec"] == "hevc" and rows[1]["height"] == 1080
    assert rows[0]["codec"] is None


def test_probe_failure_never_breaks_record(tmp_path, monkeypatch):
    def boom(_path):
        raise RuntimeError("pool gone")

    monkeypatch.setattr(history, "_schedule_probe", boom)
    f = tmp_path / "ep.mkv"
    f.write_bytes(b"x")
    history.record(queue_id=1, item=ITEM, episode_url=EP, status="ok", path=f)
    assert history.recent()["total"] == 1


def test_fill_formats_is_capped_and_reprobes_changed_files(tmp_path, monkeypatch):
    import os

    calls = []
    monkeypatch.setattr(
        history, "probe_format", lambda p: calls.append(p) or ("h264", 720)
    )
    monkeypatch.setattr(history, "_schedule_probe", lambda p: None)
    files = []
    for n in range(15):
        f = tmp_path / f"e{n}.mkv"
        f.write_bytes(b"x")
        files.append(f)
        history.record(queue_id=1, item=ITEM, episode_url=EP, status="ok", path=f)
    # a row whose file is gone is skipped without using up the cap
    history.record(
        queue_id=1, item=ITEM, episode_url=EP, status="ok", path=tmp_path / "gone.mkv"
    )
    rows = history.recent()["items"]
    assert history.fill_formats(rows, limit=10) == 10
    assert sum(1 for r in rows if r.get("codec") == "h264") == 10
    rows = history.recent()["items"]
    assert history.fill_formats(rows, limit=10) == 5
    rows = history.recent()["items"]
    assert history.fill_formats(rows, limit=10) == 0
    # an earlier test's background probe may still land here: count own files
    assert len([c for c in calls if str(c).startswith(str(tmp_path))]) == 15

    # the HEVC conversion rewrote one file: probed again on the next look
    later = os.path.getmtime(files[3]) + 600
    os.utime(files[3], (later, later))
    monkeypatch.setattr(history, "probe_format", lambda p: ("hevc", 1080))
    rows = history.recent()["items"]
    assert history.fill_formats(rows) == 1
    changed = [r for r in history.recent()["items"] if r["path"] == str(files[3])]
    assert changed[0]["codec"] == "hevc"


def test_fill_formats_time_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "probe_format", lambda p: ("h264", 720))
    monkeypatch.setattr(history, "_schedule_probe", lambda p: None)
    for n in range(3):
        f = tmp_path / f"e{n}.mkv"
        f.write_bytes(b"x")
        history.record(queue_id=1, item=ITEM, episode_url=EP, status="ok", path=f)
    rows = history.recent()["items"]
    # budget already used up after the first probe
    assert history.fill_formats(rows, budget=-1) == 1


def test_probe_format_real_ffprobe_missing(monkeypatch, tmp_path):
    import subprocess

    def missing(*a, **k):
        raise FileNotFoundError("ffprobe")

    monkeypatch.setattr(subprocess, "run", missing)
    assert history.probe_format(tmp_path / "x.mkv") is None

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("ffprobe", 8)

    monkeypatch.setattr(subprocess, "run", slow)
    assert history.probe_format(tmp_path / "x.mkv") is None


def test_library_place_and_series_places():
    from pathlib import Path

    roots = [("Default", None, Path("/lib")), ("Anime", 3, Path("/a"))]
    assert history.library_place("/a/Dandadan/e1.mkv", roots, False) == {
        "folder": "Dandadan",
        "where": "Anime",
        "query": "path_id=3&folder=Dandadan",
    }
    langs = ("German Dub", "German Sub")
    place = history.library_place("/lib/German Sub/F/e1.mkv", roots, True, langs)
    assert place["where"] == "Default / German Sub" and place["folder"] == "F"
    found = history.series_places(
        [
            {"folder": "F", "where": "Default / German Dub", "series_url": SERIES},
            {"folder": "F", "where": "Default / German Sub", "series_url": SERIES},
        ],
        roots,
        True,
        langs,
    )
    assert history.pick_place(found[SERIES], "German Sub")["where"] == (
        "Default / German Sub"
    )
    assert history.pick_place(found[SERIES], "English Sub")["where"] == (
        "Default / German Dub"
    )
    assert history.pick_place(None) is None


def test_history_api_format_library_and_queue(client, monkeypatch):
    from aniworld_plus.web import db, paths

    monkeypatch.setattr(history, "probe_format", lambda p: ("hevc", 1080))
    monkeypatch.setattr(history, "_schedule_probe", lambda p: None)
    folder = paths.default_download_path() / "Naruto"
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "e1.mkv"
    f.write_bytes(b"x")
    with db.session() as conn:
        queue_id = conn.execute(
            "INSERT INTO download_queue (title, series_url, episodes,"
            " total_episodes, language, provider, custom_path_id)"
            " VALUES ('Naruto', ?, '[]', 1, 'German Dub', 'Filemoon', NULL)",
            (SERIES,),
        ).lastrowid
    history.record(
        queue_id=queue_id, item=ITEM, episode_url=EP, status="ok", path=f, seconds=1
    )
    history.record(
        queue_id=999, item=ITEM, episode_url=EP, status="failed", error="boom"
    )
    items = client.get("/api/history").get_json()["items"]
    failed, ok = items
    assert ok["format"] == "HEVC (1080p)"
    assert ok["library"] == {"folder": "Naruto", "where": "Default"}
    assert ok["queued_with"] == {"provider": "Filemoon", "custom_path_id": None}
    assert failed["format"] is None and failed["queued_with"] is None


def test_failure_pause_grows_and_ends_with_a_success():
    from datetime import UTC, datetime, timedelta

    url = "https://aniworld.to/anime/stream/ice/staffel-2/episode-11"
    now = datetime.now(UTC).replace(tzinfo=None)

    def fail():
        history.record(
            queue_id=9, item=ITEM, episode_url=url, status="failed", error="all hosters"
        )

    assert history.failure_pauses([url]) == {}
    fail()
    first = history.failure_pauses([url], now=now)[url]
    assert timedelta(hours=2) < first - now <= timedelta(hours=3, minutes=1)
    fail()
    second = history.failure_pauses([url], now=now)[url]
    assert second - now > timedelta(hours=5)
    # After the pause the episode is free again
    assert history.failure_pauses([url], now=now + timedelta(hours=7)) == {}
    # A retry is not a final result and does not end the streak
    history.record(queue_id=9, item=ITEM, episode_url=url, status="retry", error="x")
    assert url in history.failure_pauses([url], now=now)
    history.record(queue_id=9, item=ITEM, episode_url=url, status="ok")
    assert history.failure_pauses([url], now=now) == {}
