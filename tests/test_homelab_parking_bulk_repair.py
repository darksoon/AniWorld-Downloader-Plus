"""Parked captcha episodes, queue everything missing, repair broken files."""

import json
import os

import pytest

from aniworld_plus.web import completeness, db, filehealth, worker

EPS = [f"https://s.to/serie/x/staffel-1/episode-{i}" for i in (1, 2, 3, 4)]
TIMEOUT = RuntimeError(
    "Player verification timed out for https://s.to/x. Retry and complete verification."
)


class FakeEpisode:
    selected_provider = "VOE"

    def __init__(self, behaviour):
        self.behaviour = behaviour

    def download(self):
        if isinstance(self.behaviour, Exception):
            raise self.behaviour


class FakeProvider:
    name = "VOE"


@pytest.fixture
def process(monkeypatch, client):
    monkeypatch.setattr(worker, "_RETRY_PAUSE", 0)
    monkeypatch.setattr(worker.disk_guard, "check", lambda path: None)
    tried = []

    def run(queue_id, behaviour):
        def build(url, extra, item, selected_path):
            tried.append(url)
            return FakeProvider(), FakeEpisode(behaviour(url))

        monkeypatch.setattr(worker, "_build_episode", build)
        status = worker._process(db.get_queue_item(queue_id))
        return status, tried

    return run


def _queue(episodes=EPS):
    return db.add_to_queue("X", "https://s.to/serie/x", episodes, "German Dub", "VOE")


# ---------------------------------------------------------------- parking


def test_an_unsolved_captcha_parks_the_episode_and_the_rest_completes(process):
    qid = _queue()
    status, tried = process(qid, lambda url: TIMEOUT if url == EPS[1] else None)
    assert status == "completed"
    assert tried.count(EPS[1]) == 1, "a parked episode is not retried at the end"
    original = db.get_queue_item(qid)
    assert json.loads(original["episodes"]) == [EPS[0], EPS[2], EPS[3]]
    assert original["total_episodes"] == 3 and original["errors"] in ("[]", None, "")
    parked = [i for i in db.get_queue() if i["parked"]]
    assert len(parked) == 1 and parked[0]["parked_from"] == qid
    assert json.loads(parked[0]["episodes"]) == [EPS[1]]
    assert parked[0]["status"] == "queued"


def test_two_unsolved_captchas_in_a_row_park_the_rest_untried(process):
    qid = _queue()
    status, tried = process(qid, lambda url: None if url == EPS[0] else TIMEOUT)
    assert status == "completed"
    assert tried == EPS[:3], "the fourth episode is parked without waiting again"
    parked = next(i for i in db.get_queue() if i["parked"])
    assert json.loads(parked["episodes"]) == EPS[1:]


def test_an_item_that_is_all_captcha_is_parked_itself(process):
    qid = _queue()
    status, _ = process(qid, lambda url: TIMEOUT)
    assert status == "parked"
    item = db.get_queue_item(qid)
    assert item["status"] == "queued" and item["parked"] == 1
    assert json.loads(item["episodes"]) == EPS
    assert len(db.get_queue()) == 1


def test_the_worker_skips_parked_items_until_unparked(process, client):
    qid = _queue()
    process(qid, lambda url: TIMEOUT)
    assert db.get_next_queued() is None
    counts = db.queue_counts()
    assert counts["parked"] == 1 and counts["queued"] == 0 and counts["failed"] == 1
    assert db.get_queue_page(status="failed")[1] == 1
    assert db.get_queue_page(status="active")[1] == 0
    other = db.add_to_queue("Y", "https://s.to/serie/y", ["e"], "German Dub", "VOE")
    assert client.post(f"/api/queue/{other}/unpark").status_code == 400
    assert client.post(f"/api/queue/{qid}/unpark").status_code == 200
    assert db.get_next_queued()["id"] == qid, "an unparked item runs next"
    assert db.queue_counts()["parked"] == 0


def test_parked_episodes_block_a_second_copy(process, client):
    qid = _queue()
    process(qid, lambda url: TIMEOUT)
    res = client.post(
        "/api/download",
        json={
            "episodes": EPS[:2],
            "title": "X",
            "series_url": "https://s.to/serie/x",
            "language": "German Dub",
            "provider": "VOE",
        },
    )
    assert res.status_code == 409


def test_cancelling_a_parked_item_clears_the_flag(process):
    qid = _queue()
    process(qid, lambda url: TIMEOUT)
    assert db.cancel_queue_item(qid)[0]
    assert db.get_queue_item(qid)["parked"] == 0
    assert db.requeue_item(qid) and db.get_next_queued()["id"] == qid


def test_other_failures_are_not_parked(process):
    qid = _queue(EPS[:2])
    status, tried = process(qid, lambda url: RuntimeError("HTTP 500"))
    assert status == "failed"
    assert not [i for i in db.get_queue() if i["parked"]]
    assert tried.count(EPS[0]) == 2, "ordinary failures still get their second try"


# ------------------------------------------------------- queue everything


def _report(monkeypatch, rows):
    monkeypatch.setattr(
        completeness,
        "_state",
        {
            "running": False,
            "progress": None,
            "report": {"results": rows},
        },
    )


def test_overview_and_bulk_queue(monkeypatch, client):
    def urls(n):
        return [
            f"https://aniworld.to/anime/stream/t/staffel-1/episode-{i}"
            for i in range(n)
        ]

    _report(
        monkeypatch,
        [
            {
                "folder": "A",
                "where": "",
                "series_url": "u1",
                "missing": 3,
                "missing_episodes": urls(3),
                "matched_title": "Alpha",
            },
            {"folder": "B", "where": "Lib", "series_url": "u2", "missing": 0},
            {
                "folder": "C",
                "where": "",
                "series_url": None,
                "missing": 5,
                "missing_episodes": urls(5),
            },
            {
                "folder": "D",
                "where": "",
                "series_url": "u4",
                "missing": 7,
                "missing_episodes": urls(7),
            },
            {
                "folder": "E",
                "where": "",
                "series_url": "u5",
                "missing": 1,
                "missing_episodes": urls(1),
            },
        ],
    )
    monkeypatch.setattr(completeness, "_pace", lambda *a: None)
    overview = client.get("/api/library/queue-all-missing").get_json()
    assert overview["episodes"] == 11 and overview["skipped"] == 0
    assert [t["folder"] for t in overview["titles"]] == ["D", "A", "E"]
    assert "urls" not in overview["titles"][0]

    from aniworld_plus.web import autosync

    asked = {}

    def fake(folder, where=None, episodes=None, source=None):
        asked[folder] = episodes
        if folder == "A":
            raise RuntimeError("site down")
        if folder == "E":
            return {"status": "skipped", "reason": "Already queued"}
        return {"status": "queued", "episodes": 7}

    monkeypatch.setattr(autosync, "queue_missing", fake)
    res = client.post("/api/library/queue-all-missing", json={}).get_json()
    assert res["queued"] == 7 and res["titles"] == 1
    assert asked["D"] == urls(7), "only the episodes the report lists, no extras"
    by = {r["folder"]: r for r in res["results"]}
    assert by["A"]["error"] == "site down" and by["E"]["reason"] == "Already queued"


# ------------------------------------------------------------- repairs


URL = "https://aniworld.to/anime/stream/show/staffel-1/episode-2"


@pytest.fixture
def broken(tmp_path, monkeypatch):
    folder = tmp_path / "Show"
    season = folder / "Season 1"
    season.mkdir(parents=True)
    bad = season / "Show S01E02.mkv"
    bad.write_bytes(b"x" * 10)
    info = bad.stat()
    row = {
        "folder": "Show",
        "where": "",
        "series_url": "https://aniworld.to/anime/stream/show",
        "missing_episodes": [],
        "problems": [
            {
                "kind": "broken",
                "episode": "S01E02",
                "file": "Season 1/Show S01E02.mkv",
                "reason": "unreadable",
                "size": info.st_size,
                "mtime": info.st_mtime,
            }
        ],
    }
    state = {"running": False, "progress": None, "report": {"results": [row]}}
    monkeypatch.setattr(completeness, "_state", state)
    monkeypatch.setattr(
        completeness, "_title_folders", lambda roots=None: [(folder, "", None)]
    )
    monkeypatch.setattr(completeness.paths, "download_roots", list)
    monkeypatch.setattr(completeness, "_repair_path", lambda: tmp_path / "repairs.json")
    monkeypatch.setattr(completeness, "_save_report", lambda report: None)
    monkeypatch.setattr(filehealth, "still_broken", lambda path: True)
    monkeypatch.setattr(filehealth, "available", lambda: True)
    monkeypatch.setattr(completeness.db, "file_health_forget", lambda path: None)

    def refresh(name, where=None):
        # what a re-check would find: the episode is missing while moved aside
        row["missing_episodes"] = [] if bad.exists() else [URL]

    monkeypatch.setattr(completeness, "_refresh_row", refresh)
    queued = []
    from aniworld_plus.web import autosync

    def queue_missing(folder_name, where=None, episodes=None, source=None):
        queued.append(episodes)
        return {"status": "queued", "episodes": 1}

    monkeypatch.setattr(autosync, "queue_missing", queue_missing)
    return {"bad": bad, "row": row, "queued": queued, "folder": folder}


def test_repair_moves_the_file_aside_and_queues_the_episode(broken, client):
    res = client.post(
        "/api/library/file/repair",
        json={"folder": "Show", "where": "", "file": "Season 1/Show S01E02.mkv"},
    )
    assert res.status_code == 200 and res.get_json()["url"] == URL
    assert not broken["bad"].exists()
    assert (broken["bad"].parent / "Show S01E02.mkv.defekt").exists()
    assert broken["queued"] == [[URL]]
    assert completeness.pending_repairs()[0]["episode"] == "S01E02"


def test_repair_puts_the_file_back_when_nothing_can_be_queued(broken, monkeypatch):
    from aniworld_plus.web import autosync

    monkeypatch.setattr(
        autosync,
        "queue_missing",
        lambda *a, **k: {"status": "skipped", "reason": "No language"},
    )
    with pytest.raises(LookupError):
        completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    assert broken["bad"].exists() and not completeness.pending_repairs()


def test_repair_refuses_a_file_that_is_not_reported(broken):
    with pytest.raises(LookupError):
        completeness.repair_reported_file("Show", "", "Season 1/Other S01E03.mkv")
    with pytest.raises(LookupError):
        completeness.repair_reported_file("Show", "", "../../etc/passwd")


def _lengths(monkeypatch, old, new, fine=True, old_state="broken"):
    """Fake probes: the moved-aside old file and the newly downloaded one."""
    states = {
        True: None,
        False: "Invalid data found when processing input",
        None: "probe timed out",
    }

    def probe(path):
        if str(path).endswith(".defekt"):
            error = {
                "broken": "Invalid data found when processing input",
                "fine": None,
                "unknown": "probe timed out",
            }[old_state]
            return {"duration": old, "has_video": 1, "has_audio": 1, "error": error}
        return {"duration": new, "has_video": 1, "has_audio": 1, "error": states[fine]}

    monkeypatch.setattr(completeness, "_probe_fresh", probe)


def test_the_report_row_survives_a_refused_repair(broken, monkeypatch):
    from aniworld_plus.web import autosync

    monkeypatch.setattr(
        autosync, "queue_missing", lambda *a, **k: {"status": "skipped", "reason": "x"}
    )
    with pytest.raises(LookupError):
        completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    assert len(broken["row"]["problems"]) == 1


def test_a_crash_after_the_move_still_knows_the_repair(broken, monkeypatch):
    from aniworld_plus.web import autosync

    seen = {}

    def crash(*a, **k):
        seen["pending"] = completeness.pending_repairs()
        raise KeyboardInterrupt

    monkeypatch.setattr(autosync, "queue_missing", crash)
    with pytest.raises(KeyboardInterrupt):
        completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    assert seen["pending"], "written down before the file is moved"
    assert broken["bad"].exists()


def test_settle_deletes_the_old_file_once_a_good_one_arrived(broken, monkeypatch):
    completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    backup = broken["bad"].parent / "Show S01E02.mkv.defekt"
    monkeypatch.setattr(completeness.db, "episode_url_active", lambda url: True)
    _lengths(monkeypatch, 600.0, 0.0, fine=False)
    assert completeness.settle_repairs() == (0, 0), "still downloading"
    assert backup.exists()
    broken["bad"].write_bytes(b"good" * 10)
    _lengths(monkeypatch, 600.0, 1400.0)
    assert completeness.settle_repairs() == (1, 0)
    assert not backup.exists() and broken["bad"].exists()
    assert not completeness.pending_repairs()


def test_a_probe_that_cannot_judge_never_deletes_the_old_file(broken, monkeypatch):
    completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    backup = broken["bad"].parent / "Show S01E02.mkv.defekt"
    broken["bad"].write_bytes(b"new")
    monkeypatch.setattr(completeness.db, "episode_url_active", lambda url: False)
    _lengths(monkeypatch, 600.0, 600.0, fine=None)
    assert completeness.settle_repairs() == (0, 0)
    assert backup.exists() and completeness.pending_repairs()


def test_a_readable_but_shorter_download_does_not_replace_the_old_file(
    broken, monkeypatch
):
    completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    backup = broken["bad"].parent / "Show S01E02.mkv.defekt"
    broken["bad"].write_bytes(b"short-new")
    monkeypatch.setattr(completeness.db, "episode_url_active", lambda url: False)
    _lengths(monkeypatch, 840.0, 120.0)
    assert completeness.settle_repairs() == (0, 1)
    assert broken["bad"].read_bytes() == b"x" * 10 and not backup.exists()


def test_an_unmounted_library_keeps_the_repair_open(broken, monkeypatch):
    completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    backup = broken["bad"].parent / "Show S01E02.mkv.defekt"
    hidden = broken["folder"].with_name("Show-away")
    broken["folder"].rename(hidden)
    assert completeness.settle_repairs() == (0, 0)
    assert completeness.pending_repairs()
    hidden.rename(broken["folder"])
    assert backup.exists()


def test_settle_puts_the_old_file_back_when_the_download_failed(broken, monkeypatch):
    monkeypatch.setattr(completeness, "REPAIR_QUEUE_GRACE", 0)
    completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    backup = broken["bad"].parent / "Show S01E02.mkv.defekt"
    monkeypatch.setattr(completeness.db, "episode_url_active", lambda url: False)
    _lengths(monkeypatch, 600.0, 0.0, fine=False)
    assert completeness.settle_repairs() == (0, 1)
    assert broken["bad"].exists() and not backup.exists()
    assert broken["bad"].read_bytes() == b"x" * 10


def test_settle_keeps_the_longer_file_when_the_new_one_is_broken_too(
    broken, monkeypatch
):
    completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    backup = broken["bad"].parent / "Show S01E02.mkv.defekt"
    broken["bad"].write_bytes(b"new-but-broken")
    monkeypatch.setattr(completeness.db, "episode_url_active", lambda url: False)
    _lengths(monkeypatch, 600.0, 30.0, fine=False)
    assert completeness.settle_repairs() == (0, 1)
    assert broken["bad"].read_bytes() == b"x" * 10 and not backup.exists()


def test_automatic_repair_rules(broken, monkeypatch):
    row = broken["row"]
    row["problems"][0]["reason"] = "short"
    assert completeness.auto_repair([row]) == 0, "a guess stays a manual decision"
    row["problems"][0]["reason"] = "unreadable"
    completeness.set_auto_repair(False)
    assert completeness.auto_repair([row]) == 0
    completeness.set_auto_repair(True)
    row["manual"] = False
    monkeypatch.setattr(completeness.db, "get_folder_match", lambda name: None)
    assert completeness.auto_repair([row]) == 0, "never on a loose search match"
    row["manual"] = True
    assert completeness.auto_repair([dict(row)]) == 1
    assert os.path.exists(str(broken["bad"]) + ".defekt")
    assert completeness.auto_repair([dict(row)]) == 0, "one attempt per file and week"


def test_a_failed_automatic_start_may_try_again(broken, monkeypatch):
    row = broken["row"]
    row["manual"] = True
    calls = []

    def refuse(*a, **k):
        calls.append(1)
        raise LookupError("This copy is already in the queue.")

    monkeypatch.setattr(completeness, "repair_reported_file", refuse)
    assert completeness.auto_repair([dict(row)]) == 0
    assert completeness.auto_repair([dict(row)]) == 0
    assert len(calls) == 2, "not locked out for a week after a refusal"


def _repair_now(broken, monkeypatch, active=False):
    completeness.repair_reported_file("Show", "", "Season 1/Show S01E02.mkv")
    monkeypatch.setattr(completeness.db, "episode_url_active", lambda url: active)
    return broken["bad"].parent / "Show S01E02.mkv.defekt"


def test_an_old_file_that_cannot_be_probed_is_never_deleted(broken, monkeypatch):
    backup = _repair_now(broken, monkeypatch)
    broken["bad"].write_bytes(b"two-seconds")
    _lengths(monkeypatch, 20.0, 2.0, fine=True, old_state="unknown")
    assert completeness.settle_repairs() == (0, 0)
    assert backup.exists() and completeness.pending_repairs()


def test_the_length_the_check_measured_is_the_floor(broken, monkeypatch):
    broken["row"]["problems"][0]["duration"] = 1400.0
    backup = _repair_now(broken, monkeypatch)
    broken["bad"].write_bytes(b"short-new")
    _lengths(monkeypatch, 0.0, 300.0, fine=True)
    assert completeness.settle_repairs() == (0, 1)
    assert broken["bad"].read_bytes() == b"x" * 10 and not backup.exists()


def test_a_longer_but_unreadable_download_does_not_win(broken, monkeypatch):
    backup = _repair_now(broken, monkeypatch)
    broken["bad"].write_bytes(b"long-but-silent")
    _lengths(monkeypatch, 10.0, 20.0, fine=False)
    assert completeness.settle_repairs() == (0, 1)
    assert broken["bad"].read_bytes() == b"x" * 10 and not backup.exists()


def test_an_old_file_that_reads_fine_again_is_kept(broken, monkeypatch):
    backup = _repair_now(broken, monkeypatch)
    broken["bad"].write_bytes(b"new")
    _lengths(monkeypatch, 600.0, 600.0, fine=True, old_state="fine")
    assert completeness.settle_repairs() == (0, 1)
    assert broken["bad"].read_bytes() == b"x" * 10 and not backup.exists()


def test_an_invisible_backup_is_not_forgotten_at_once(broken, monkeypatch):
    backup = _repair_now(broken, monkeypatch)
    hidden = backup.with_name("elsewhere")
    backup.rename(hidden)
    assert completeness.settle_repairs() == (0, 0)
    assert completeness.pending_repairs(), "kept while the file is out of sight"
    hidden.rename(backup)


def test_storage_errors_are_not_broken_files():
    assert filehealth._reason({"error": "[Errno 5] Input/output error"}) is None
    assert filehealth._reason({"error": "Invalid data found"}) == "unreadable"


def test_body_less_writes_need_the_json_header(client):
    assert client.post("/api/library/auto-repair").status_code == 415
    assert client.post("/api/library/queue-all-missing").status_code == 415
    res = client.post(
        "/api/library/auto-repair", json={"enabled": True}, headers={"Origin": "null"}
    )
    assert res.status_code == 403


def test_refresh_keeps_what_the_report_knew_when_the_site_fails(monkeypatch):
    rows = [{"folder": "A", "where": "", "series_url": "u", "missing": 2, "have": 3}]
    _report(monkeypatch, rows)
    monkeypatch.setattr(completeness, "_save_report", lambda report: None)
    root = completeness.Path("/")
    monkeypatch.setattr(completeness.paths, "download_roots", lambda: [("L", 1, root)])
    monkeypatch.setattr(
        completeness, "_title_folders", lambda roots=None: [(root / "A", "", 1)]
    )
    monkeypatch.setattr(
        completeness,
        "_check_folder",
        lambda *a, **k: {"folder": "A", "where": "", "have": 4, "status": "error"},
    )
    completeness._refresh_row("A", "")
    row = completeness._state["report"]["results"][0]
    assert row["series_url"] == "u" and row["have"] == 4 and row["missing"] == 2


# ------------------------------------------------- audit: parking details


def test_a_parked_item_does_not_block_autosync_for_the_series(process):
    qid = _queue()
    process(qid, lambda url: TIMEOUT)
    assert not db.is_series_queued_or_running("https://s.to/serie/x")
    busy = db.active_episode_urls("https://s.to/serie/x", "German Dub", None)
    assert len(busy) == len(EPS), "but its episodes are never queued a second time"
    counts = db.queue_counts()
    assert counts["finished"] == 0 and counts["all"] == 1


def test_episodes_are_not_lost_when_parking_itself_fails(process, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(db, "park_episodes", boom)
    qid = _queue()
    status, _ = process(qid, lambda url: TIMEOUT if url == EPS[1] else None)
    item = db.get_queue_item(qid)
    assert status == "completed"
    assert [e["url"] for e in json.loads(item["errors"])] == [EPS[1]]


# --------------------------------------------- report follows the downloads


def test_a_finished_download_refreshes_the_rows_of_its_series(monkeypatch):
    rows = [
        {
            "folder": "A",
            "where": "Lib",
            "series_url": "https://aniworld.to/anime/stream/a/",
        },
        {
            "folder": "B",
            "where": "",
            "series_url": "https://aniworld.to/anime/stream/b",
        },
        {"folder": "C", "where": "", "series_url": None},
    ]
    _report(monkeypatch, rows)
    seen = []
    monkeypatch.setattr(
        completeness, "_refresh_row", lambda f, w=None: seen.append((f, w))
    )
    assert completeness.refresh_series("https://aniworld.to/anime/stream/a") == 1
    assert seen == [("A", "Lib")]
    assert completeness.refresh_series(None) == 0


def test_the_button_updates_a_row_the_report_got_wrong(monkeypatch, client):
    from aniworld_plus.web import autosync

    monkeypatch.setattr(
        autosync, "queue_missing", lambda *a, **k: {"status": "up-to-date"}
    )
    seen = []
    monkeypatch.setattr(
        completeness, "_refresh_row", lambda f, w=None: seen.append((f, w))
    )
    res = client.post(
        "/api/library/queue-missing", json={"folder": "A", "where": "Lib"}
    )
    assert res.get_json()["refreshed"] is True and seen == [("A", "Lib")]


def test_queue_all_runs_as_a_background_job(monkeypatch, client):
    import threading
    import time

    from aniworld_plus.web import autosync

    urls = [
        f"https://aniworld.to/anime/stream/t/staffel-1/episode-{i}" for i in range(2)
    ]
    _report(
        monkeypatch,
        [
            {"folder": f, "where": "", "series_url": f, "missing_episodes": urls}
            for f in ("A", "B")
        ],
    )
    monkeypatch.setattr(completeness, "_pace", lambda *a: None)
    monkeypatch.setattr(
        completeness,
        "_bulk_job",
        dict(completeness._bulk_job, running=False, result=None, error=None),
    )
    gate = threading.Event()

    def slow(folder, where=None, episodes=None):
        gate.wait(5)
        return {"status": "queued", "episodes": len(episodes)}

    monkeypatch.setattr(autosync, "queue_missing", slow)
    res = client.post("/api/library/queue-all-missing/start", json={})
    assert res.status_code == 202
    assert res.get_json()["running"] is True
    # a second start while it runs is refused
    assert (
        client.post("/api/library/queue-all-missing/start", json={}).status_code == 409
    )
    status = client.get("/api/library/queue-all-missing/status").get_json()
    assert status["running"] is True

    gate.set()
    deadline = time.monotonic() + 5
    while status["running"] and time.monotonic() < deadline:
        time.sleep(0.02)
        status = client.get("/api/library/queue-all-missing/status").get_json()
    assert status["running"] is False
    assert status["result"]["queued"] == 4
    assert status["done"] == status["total"] == 2
