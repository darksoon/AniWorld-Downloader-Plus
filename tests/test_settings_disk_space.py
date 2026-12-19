"""Free space under the download path, shown on the settings page."""

import shutil

from aniworld_plus.web import db


def test_disk_space_reports_the_download_path(client, downloads):
    body = client.get("/api/settings/disk-space").get_json()
    usage = shutil.disk_usage(downloads)
    assert body["path"] == str(downloads)
    assert body["measured_at"] == str(downloads)
    assert body["total"] == usage.total
    assert 0 <= body["free"] <= body["total"]
    assert body["min_free"] == 5 * 1024**3


def test_a_path_not_created_yet_is_measured_at_its_parent(
    client, downloads, monkeypatch
):
    missing = downloads / "not" / "there"
    monkeypatch.setenv("ANIWORLD_DOWNLOAD_PATH", str(missing))
    body = client.get("/api/settings/disk-space").get_json()
    assert body["path"] == str(missing)
    assert body["measured_at"] == str(downloads)
    assert body["free"] is not None


def test_an_unreadable_disk_comes_back_empty(client, monkeypatch):
    def broken(_path):
        raise OSError("stale file handle")

    monkeypatch.setattr(shutil, "disk_usage", broken)
    body = client.get("/api/settings/disk-space").get_json()
    assert body["free"] is None
    assert body["total"] is None


def test_disk_space_is_only_for_admins(auth_client):
    db.create_user("root", "hunter2hunter2", role="admin")
    db.create_user("bob", "hunter2hunter2")
    auth_client.post("/login", data={"username": "bob", "password": "hunter2hunter2"})
    assert auth_client.get("/api/settings/disk-space").status_code == 403


def test_disk_space_does_not_write(client):
    assert client.post("/api/settings/disk-space").status_code == 405
