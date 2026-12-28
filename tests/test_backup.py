"""Backups: complete, private, and only a real one comes back."""

import io
import json
import os
import sqlite3
import zipfile

import pytest

from aniworld_plus.web import backup, db
from aniworld_plus.web.views import ADMIN_ENDPOINTS


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setattr(backup, "_home", lambda: folder)
    db.init_db()
    (folder / ".env").write_text(
        "ANIWORLD_LANGUAGE=German Dub\nANIWORLD_TELEGRAM_BOT_TOKEN=tok\nOTHER=1\n"
    )
    (folder / "homelab_queue_pause.json").write_text('{"paused": true}')
    return folder


def packed(files):
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as pack:
        for name, data in files.items():
            pack.writestr(name, data)
    return held.getvalue()


def test_the_way_there_and_back(home, queue_item):
    user = db.create_user("kim", "a-long-password")
    waiting, done = queue_item("Waiting"), queue_item("Done")
    db.set_queue_status(done, "completed")
    name = backup.make()
    if os.name == "posix":
        assert (backup.folder() / name).stat().st_mode & 0o077 == 0

    db.set_password(user, "another-password")
    queue_item("Later")
    (home / ".env").write_text("ANIWORLD_LANGUAGE=German Sub\nOTHER=2\n")
    (home / "homelab_queue_pause.json").write_text('{"paused": false}')

    backup.restore_held(name)
    assert backup.state()["waiting"] and len(backup.held()) == 2
    assert len(db.get_queue()) == 3, "nothing changes before the restart"
    env = (home / ".env").read_text()
    assert "German Dub" in env and "tok" in env and "OTHER=2" in env
    assert json.loads((home / "homelab_queue_pause.json").read_text())["paused"]

    backup.apply_waiting()
    assert not backup.state()["waiting"]
    states = {item["id"]: item["status"] for item in db.get_queue()}
    assert states == {waiting: "cancelled", done: "completed"}
    assert db.verify_user("kim", "a-long-password")
    assert db.get_user(user)["password_changed_at"], "old sign-ins have ended"
    left = {p.name for p in home.iterdir()}
    assert left == {".env", ".env.lock", "homelab_queue_pause.json", "backups"} | (
        left & {".env.lock"}
    )


def test_a_download_has_no_tokens(client, monkeypatch):
    monkeypatch.setenv("ANIWORLD_TELEGRAM_BOT_TOKEN", "123:very-secret")
    answer = client.get("/api/backup/download")
    with zipfile.ZipFile(io.BytesIO(answer.data)) as pack:
        assert {"aniworld.db", "settings.env", "about.json"} <= set(pack.namelist())
        assert b"very-secret" not in pack.read("settings.env")
    post = client.post
    kind = {"content_type": "application/zip"}
    assert post("/api/backup/upload", data=answer.data, **kind).status_code == 200
    assert client.get("/api/backup").get_json()["waiting"] is True
    assert client.delete("/api/backup/restore").get_json()["waiting"] is False


def _database(tmp_path, *statements):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as conn:
        for statement in statements:
            conn.execute(statement)
    conn.close()
    data = path.read_bytes()
    path.unlink()
    return data


def test_what_is_no_backup_is_refused(client, home, tmp_path):
    tables = ("CREATE TABLE users (id)", "CREATE TABLE download_queue (status)")
    trigger = (
        "CREATE TRIGGER t AFTER INSERT ON users BEGIN DELETE FROM download_queue; END"
    )
    bad = [
        b"no zip",
        packed({"x": "y"}),
        packed({"aniworld.db": b"SQLite format 3"}),
        packed({"aniworld.db": _database(tmp_path, tables[0])}),
        packed({"aniworld.db": _database(tmp_path, *tables, trigger)}),
        packed({"aniworld.db": _database(tmp_path, *tables), "settings.env": b"\xff"}),
    ]
    before = (home / ".env").read_text()
    for data in bad:
        answer = client.post(
            "/api/backup/upload", data=data, content_type="application/zip"
        )
        assert answer.status_code == 400, data[:40]
    assert not backup.state()["waiting"] and (home / ".env").read_text() == before
    assert not [p for p in home.iterdir() if p.name.startswith(".restore")]
    post = client.post
    for name in ("../x.zip", "aniworld-20260101-000000.zip", None, 5):
        assert post("/api/backup/restore", json={"name": name}).status_code == 400
    assert post("/api/backup/upload", json={"a": 1}).status_code == 415


def test_one_a_day_and_the_newest_stay(monkeypatch, home):
    monkeypatch.setenv("ANIWORLD_BACKUPS", "2")
    assert backup.daily() and not backup.daily()
    backup.folder().joinpath("mine.zip").write_bytes(b"x")
    for day in (1, 2):
        old = backup.folder() / f"aniworld-2020010{day}-000000.zip"
        old.write_bytes(b"x")
    monkeypatch.setattr(backup, "_due", lambda: True)
    assert backup.daily()
    names = [row["name"] for row in backup.held()]
    assert len(names) == 2 and not any("-2020010" in name for name in names)
    assert (backup.folder() / "mine.zip").exists()
    monkeypatch.setenv("ANIWORLD_BACKUPS", "0")
    assert not backup.daily()


def test_an_update_and_a_day_make_it_due(monkeypatch):
    from aniworld_plus.web import version

    backup.make()
    made = backup.datetime.fromisoformat(backup.held()[0]["made"]).timestamp()
    assert not backup._due(made + 3600)
    assert backup._due(made + backup.DAY)
    monkeypatch.setattr(version, "get_version", lambda: "99")
    assert backup._due(made)


def test_only_admins(auth_app):
    db.create_user("boss", "a-long-password", role="admin")
    db.create_user("kim", "a-long-password")
    client = auth_app.test_client()
    client.post("/login", data={"username": "kim", "password": "a-long-password"})
    assert client.get("/api/backup/download").status_code == 403
    for name in ("list", "make", "download", "restore", "keep", "upload"):
        assert f"api.backup_{name}" in ADMIN_ENDPOINTS


def test_a_restore_can_be_taken_back(home):
    (home / "custom.css").write_text("a{}")
    name = backup.make()
    (home / ".env").write_text("ANIWORLD_LANGUAGE=German Sub\nOTHER=2\n")
    (home / "homelab_queue_pause.json").unlink()
    (home / "custom.css").write_text("b{}")
    backup.restore_held(name)
    assert (home / "custom.css").read_text() == "a{}"
    (home / "custom.css").write_text("c{}")  # changed by hand meanwhile
    backup.restore_held(name)  # a second one does not forget the first state
    backup.cancel_restore()
    env = (home / ".env").read_text()
    assert "ANIWORLD_LANGUAGE=German Sub" in env and "tok" not in env
    assert not (home / "homelab_queue_pause.json").exists()
    assert (home / "custom.css").read_text() == "c{}"
    assert not backup.state()["waiting"] and not backup._undo().exists()


def test_a_failed_restore_changes_nothing(home, monkeypatch):
    from aniworld_plus import env

    name = backup.make()
    (home / "homelab_queue_pause.json").write_text('{"paused": false}')

    def full(*args):
        raise OSError("No space left")

    with monkeypatch.context() as patch:
        patch.setattr(env, "persist_env_values", full)
        with pytest.raises(OSError):
            backup.restore_held(name)
    assert not backup.state()["waiting"]
    assert not json.loads((home / "homelab_queue_pause.json").read_text())["paused"]


def test_a_film_moved_aside_comes_back(tmp_path):
    from aniworld_plus.web import upgrades

    name = backup.make()
    film = tmp_path / "Film.mkv"
    film.with_name("Film.mkv.upgrade").write_text("old")
    upgrades.entries()  # makes the table
    with db.session() as conn:
        conn.execute(
            "INSERT INTO homelab_upgrades (kind, source_url, path, status, backup)"
            " VALUES ('library', 'x', ?, 'queued', ?)",
            (str(film), f"{film}.upgrade"),
        )
    backup.restore_held(name)
    backup.apply_waiting()
    assert film.read_text() == "old"


def test_sign_ins_and_deleted_keys_stay_ended():
    user = db.create_user("kim", "a-long-password")
    first = db.create_api_key("a", "hash-a", "a", "admin")
    db.create_api_key("b", "hash-b", "b", "read")
    name = backup.make()
    db.delete_api_key(first)
    backup.restore_held(name)
    ready = backup.time.time()
    backup.apply_waiting()
    assert db.get_user(user)["password_changed_at"] >= ready
    assert not db.verify_api_key("hash-a") and db.verify_api_key("hash-b")


def test_a_new_machine_gets_the_keys():
    db.create_api_key("a", "hash-a", "a", "admin")
    name = backup.make()
    backup.restore_held(name)
    os.unlink(db.DB_PATH)
    db.init_db()
    backup.apply_waiting()
    assert db.verify_api_key("hash-a")


def test_a_damaged_or_future_one_stops_nothing(client):
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("about.json", json.dumps({"a": list(range(500))}))
    data = bytearray(held.getvalue())
    data[60:90] = b"\xff" * 30
    backup.folder().mkdir()
    (backup.folder() / "aniworld-20990101-000000.zip").write_bytes(data)
    assert client.get("/api/backup").status_code == 200
    (backup.folder() / "aniworld-20990101-000000.zip").write_bytes(
        packed({"about.json": '{"made": "2099-01-01T00:00:00+00:00"}'})
    )
    assert backup.daily() and not backup.daily()
    assert "2099" not in backup.held()[0]["name"]
