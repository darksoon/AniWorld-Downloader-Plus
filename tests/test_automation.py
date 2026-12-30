"""What Plus does on its own: wait for free space, try again, swap finds."""

import io
import json
from datetime import UTC, datetime, timedelta

import pytest

from aniworld_plus.web import (
    auto_retry,
    backup,
    db,
    disk_guard,
    history,
    library_poster,
    queue_pause,
    upgrades,
    worker,
)

FULL = "No space left on device: only 0.1 GB free"
URL = "https://aniworld.to/anime/stream/x/staffel-1/episode-1"
LATER = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=4)


@pytest.fixture
def clock(monkeypatch):
    """Time that only passes while something sleeps."""
    now = [1000.0]
    monkeypatch.setattr(worker.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(worker.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


def test_a_full_disk_holds_the_queue_until_there_is_room(
    client, queue_item, monkeypatch, clock
):
    queue_id = queue_item("Naruto")
    answers = iter([FULL, FULL, None])
    seen = []

    def check(path):
        seen.append(queue_pause.blocked())
        return next(answers)

    monkeypatch.setattr(disk_guard, "check", check)
    assert worker._wait_for_room(queue_id, None) is None
    assert [s and s["reason"] for s in seen] == [None, "disk", "disk"]
    assert queue_pause.blocked() is None


def test_a_cancel_ends_the_wait_for_room(client, queue_item, monkeypatch, clock):
    queue_id = queue_item("Naruto")
    monkeypatch.setattr(disk_guard, "check", lambda path: FULL)
    monkeypatch.setattr(db, "cancel_flags", lambda _id: (True, False))
    assert worker._wait_for_room(queue_id, None) is None
    assert queue_pause.blocked() is None


def _failed(queue_item, error, times=1, status="failed", source="manual"):
    queue_id = queue_item("X", episodes=[URL], source=source)
    item = db.get_queue_item(queue_id)
    for _ in range(times):
        history.record(
            queue_id=queue_id, item=item, episode_url=URL, status="failed", error=error
        )
    db.update_queue_errors(queue_id, [{"url": URL, "error": error}])
    db.set_queue_status(queue_id, status)
    return queue_id


@pytest.fixture
def make(client):
    def add(title, episodes, source):
        return db.add_to_queue(
            title=title,
            series_url="https://aniworld.to/anime/stream/x",
            episodes=episodes,
            language="German Dub",
            provider="VOE",
            source=source,
        )

    return add


@pytest.mark.parametrize("status", ["failed", "completed"])
def test_a_failed_download_is_tried_again_after_its_pause(make, status):
    queue_id = _failed(make, "Read timed out", status=status)
    assert auto_retry.due() == []
    assert auto_retry.due(now=LATER) == [queue_id]


def test_run_puts_it_back_into_the_queue(make, monkeypatch):
    queue_id = _failed(make, "Read timed out")
    monkeypatch.setattr(auto_retry, "due", lambda: [queue_id])
    monkeypatch.setenv("ANIWORLD_QUEUE_AUTO_RETRY", "0")
    assert auto_retry.run() == 0
    monkeypatch.setenv("ANIWORLD_QUEUE_AUTO_RETRY", "1")
    assert auto_retry.run() == 1
    row = db.get_queue_item(queue_id)
    assert row["status"] == "queued" and json.loads(row["errors"]) == []


@pytest.mark.parametrize(
    ("error", "times", "status", "source"),
    [
        ("No provider data found for language 'German Dub'", 1, "failed", "manual"),
        ("captcha needed", 1, "failed", "manual"),
        ("Read timed out", auto_retry.MAX_FAILURES, "failed", "manual"),
        ("Read timed out", 1, "cancelled", "manual"),
        ("Read timed out", 1, "failed", "repair"),
        ("Read timed out", 1, "failed", "upgrade"),
    ],
)
def test_what_waiting_does_not_help_stays_failed(make, error, times, status, source):
    _failed(make, error, times=times, status=status, source=source)
    assert auto_retry.due(now=LATER + timedelta(days=1)) == []


def test_an_episode_queued_again_by_hand_is_left_alone(make):
    _failed(make, "Read timed out")
    make("X", [URL], "manual")
    assert auto_retry.due(now=LATER) == []


@pytest.mark.parametrize(("switch", "swapped"), [("0", [1]), ("1", [1, 2, 3])])
def test_library_finds_are_swapped_only_when_asked_for(
    client, monkeypatch, switch, swapped
):
    from aniworld_plus.web import library_upgrades

    rows = [
        {"id": 1, "status": "available", "kind": upgrades.KIND_QUALITY},
        {"id": 2, "status": "available", "kind": upgrades.KIND_DUB},
        {"id": 3, "status": "available", "kind": upgrades.KIND_LIBRARY},
        {"id": 4, "status": "watching", "kind": upgrades.KIND_LIBRARY},
    ]
    done = []
    monkeypatch.setenv("ANIWORLD_UPGRADE_AUTO_ALL", switch)
    monkeypatch.setattr(upgrades, "check_films", list)
    monkeypatch.setattr(upgrades, "scan_dubs", lambda: 0)
    monkeypatch.setattr(library_upgrades, "run", list)
    monkeypatch.setattr(upgrades, "entries", lambda **_kw: rows)
    monkeypatch.setattr(upgrades, "start_swap", done.append)
    upgrades.run_check()
    assert done == swapped


def test_an_online_poster_never_comes_from_the_own_network(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from aniworld_plus import providers
    from aniworld_plus.models.common import http

    page = SimpleNamespace(poster_url="http://192.168.1.1/poster.jpg")
    monkeypatch.setattr(
        providers,
        "resolve_provider",
        lambda url: SimpleNamespace(series_cls=lambda url: page),
    )
    monkeypatch.setattr(http, "public_addresses", lambda host: [])
    target, miss = tmp_path / "a.jpg", tmp_path / "a.miss"
    assert library_poster._fetch_online("X", URL, target, miss, "k") is None
    assert miss.exists() and not target.exists()


def test_a_backup_upload_over_the_limit_is_refused(client, monkeypatch):
    monkeypatch.setattr(backup, "MAX_UPLOAD", 1000)
    restored = []
    monkeypatch.setattr(backup, "restore", lambda file: restored.append(file))
    answer = client.post(
        "/api/backup/upload",
        data=io.BytesIO(b"x" * 5000),
        content_type="application/zip",
    )
    assert answer.status_code == 413
    assert not restored


@pytest.mark.parametrize(
    "noise", ["", "print('odd packet', file=sys.stderr, flush=True);"]
)
def test_a_forced_cancel_reaches_a_silent_or_noisy_ffmpeg(monkeypatch, tmp_path, noise):
    import sys
    import time

    from aniworld_plus.models.common import common

    code = f"import sys,time\nfor _ in range(300):\n    {noise}time.sleep(0.1)"
    args = [sys.executable, "-c", code, str(tmp_path / "out.mkv")]
    monkeypatch.setattr(common.ffmpeg, "compile", lambda *_a, **_k: list(args))
    monkeypatch.setattr(common, "_force_cancel_requested", lambda *_a: True)
    started = time.monotonic()
    with pytest.raises(common.DownloadCancelled):
        common._run_ffmpeg_with_progress(None)
    assert time.monotonic() - started < 15
