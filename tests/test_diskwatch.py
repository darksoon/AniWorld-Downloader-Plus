"""Disk space is measured in the background; requests never wait for a disk."""

import threading
import time

import pytest

from aniworld_plus.web import diskwatch


@pytest.fixture
def background(monkeypatch):
    monkeypatch.setattr(diskwatch, "inline", False)
    monkeypatch.setattr(diskwatch, "_latest", None)
    monkeypatch.setattr(diskwatch, "ensure_started", lambda: None)


def _result(free):
    return {
        "at": 1.0,
        "stuck": False,
        "locations": [{"label": "Pool", "path": "/p", "exists": True, "free": free}],
        "storage": {"key": "/p", "total": 100, "free": free},
    }


def test_a_request_gets_the_last_value_without_measuring(background, monkeypatch):
    def hang():
        pytest.fail("a request measured the disks itself")

    monkeypatch.setattr(diskwatch, "measure", hang)
    assert diskwatch.snapshot() is None
    monkeypatch.setattr(diskwatch, "_latest", _result(50))
    assert diskwatch.snapshot()["locations"][0]["free"] == 50


def test_a_hanging_disk_marks_storage_unavailable(background, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(diskwatch, "_latest", _result(50))
    monkeypatch.setattr(diskwatch, "TIMEOUT", 0.05)

    def hang():
        release.wait(5)
        return _result(70)

    monkeypatch.setattr(diskwatch, "measure", hang)
    runner = threading.Thread(target=diskwatch._measure_once, daemon=True)
    runner.start()
    deadline = time.monotonic() + 5
    while not diskwatch.snapshot()["stuck"] and time.monotonic() < deadline:
        time.sleep(0.01)
    stuck = diskwatch.snapshot()
    assert stuck["stuck"] is True
    assert stuck["locations"][0]["free"] is None
    assert stuck["storage"]["free"] is None
    # the request side still answers at once
    started = time.monotonic()
    diskwatch.snapshot()
    assert time.monotonic() - started < 0.5

    release.set()
    runner.join(5)
    assert diskwatch.snapshot()["locations"][0]["free"] == 70


def test_health_reports_a_stuck_disk_without_waiting(client, background, monkeypatch):
    from aniworld_plus.web import worker

    monkeypatch.setattr(worker, "is_alive", lambda: True)
    monkeypatch.setattr(diskwatch, "_latest", diskwatch._stuck(_result(50)))
    body = client.get("/api/health").get_json()
    assert "storage unavailable: Pool" in body["problems"]
    assert client.get("/api/storage").get_json() == {"storage": None}


def test_storage_waits_for_a_measurement_of_a_new_path(
    client, background, monkeypatch, tmp_path
):
    from aniworld_plus.web import paths

    woken = []
    monkeypatch.setattr(diskwatch, "refresh_soon", lambda: woken.append(1))
    monkeypatch.setattr(paths, "default_download_path", lambda: tmp_path / "other")
    monkeypatch.setattr(diskwatch, "_latest", _result(50))
    assert client.get("/api/storage").get_json() == {"storage": None}
    assert woken == [1]


def test_public_health_names_no_titles_or_urls(client, queue_item, monkeypatch):
    from aniworld_plus.playwright import captcha
    from aniworld_plus.web import db, queue_pause

    monkeypatch.setattr(
        captcha,
        "_captcha_holder",
        {"url": "https://s.to/serie/secret-title", "since": time.time(), "queue_id": 3},
    )
    monkeypatch.setattr(
        queue_pause,
        "blocked",
        lambda now=None: {"reason": "throttle", "until": 5.0, "site": "Secret Title"},
    )
    queue_id = queue_item("Secret Title")
    db.set_queue_status(queue_id, "running")
    body = client.get("/api/health").get_json()
    text = str(body)
    assert "secret" not in text.lower()
    assert body["queue_pause"] == {"reason": "throttle", "until": 5.0}
    assert body["captcha_holder"]["queue_id"] == 3
