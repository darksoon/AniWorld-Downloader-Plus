"""Disk guard before downloads and the /api/health answer."""

from collections import namedtuple

from aniworld_plus.web import db, disk_guard, worker

Usage = namedtuple("Usage", "total used free")


def test_enough_room_passes(monkeypatch, tmp_path):
    monkeypatch.setattr(
        disk_guard.shutil, "disk_usage", lambda p: Usage(0, 0, 50 * 1024**3)
    )
    assert disk_guard.check(tmp_path / "missing" / "deeper") is None


def test_a_full_disk_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(disk_guard.shutil, "disk_usage", lambda p: Usage(0, 0, 1024**3))
    message = disk_guard.check(tmp_path)
    assert message.startswith("No space left on device")


def test_zero_switches_the_check_off(monkeypatch, tmp_path):
    monkeypatch.setenv("ANIWORLD_MIN_FREE_GB", "0")
    monkeypatch.setattr(disk_guard.shutil, "disk_usage", lambda p: Usage(0, 0, 0))
    assert disk_guard.check(tmp_path) is None


def test_the_worker_fails_the_item_without_downloading(monkeypatch, queue_item):
    monkeypatch.setattr(
        disk_guard, "check", lambda path: "No space left on device: test"
    )
    queue_id = queue_item("Naruto")
    item = db.get_queue_item(queue_id)
    assert worker._process(item) == "failed"
    row = db.get_queue_item(queue_id)
    assert row["status"] == "failed"
    assert "No space left" in row["errors"]


def test_health_is_ok_with_room(client, monkeypatch):
    monkeypatch.setattr(worker, "is_alive", lambda: True)
    monkeypatch.setattr(
        disk_guard.shutil, "disk_usage", lambda p: Usage(0, 0, 50 * 1024**3)
    )
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["ok"] is True


def test_health_reports_a_dead_worker(client, monkeypatch):
    monkeypatch.setattr(worker, "is_alive", lambda: False)
    monkeypatch.setattr(
        disk_guard.shutil, "disk_usage", lambda p: Usage(0, 0, 50 * 1024**3)
    )
    response = client.get("/api/health")
    assert response.status_code == 503
    assert "queue worker is not running" in response.get_json()["problems"]


def test_unreadable_free_space_is_refused(monkeypatch, tmp_path):
    def broken(path):
        raise OSError("stale")

    monkeypatch.setattr(disk_guard.shutil, "disk_usage", broken)
    assert disk_guard.check(tmp_path).startswith("Target not reachable")


def test_odd_minimum_values_fall_back(monkeypatch):
    for value in ("nan", "inf", "abc"):
        monkeypatch.setenv("ANIWORLD_MIN_FREE_GB", value)
        assert disk_guard.min_free_bytes() == 5 * 1024**3


def test_health_needs_no_login(client):
    from aniworld_plus.web import app as app_module

    assert "api.health" in app_module._PUBLIC_ENDPOINTS
