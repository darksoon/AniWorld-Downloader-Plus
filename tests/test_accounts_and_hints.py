"""Changing passwords, retrying from the bell, subtitles for now, room needed."""

import json

import pytest

from aniworld_plus.web import db, diskwatch, history, paths, watchlist

OLD, NEW = "the-old-password", "the-new-password"
SHOW = "https://aniworld.to/anime/stream/show"


def _login(app, name, password):
    client = app.test_client()
    client.post("/login", data={"username": name, "password": password})
    return client


def _expire(client):
    """The account is looked at again once a minute."""
    with client.session_transaction() as session:
        session["_role_checked"] = 0


def _signed_in(client):
    _expire(client)
    return client.get("/api/queue").status_code == 200


@pytest.fixture
def users(auth_app):
    db.create_user("boss", OLD, role="admin")
    return db.create_user("kim", OLD)


def _change(client, **fields):
    form = {"current": OLD, "password": NEW, "confirm": NEW, **fields}
    return client.post("/account", data=form)


def test_a_new_password_signs_the_other_devices_out(auth_app, users):
    here, there = (_login(auth_app, "kim", OLD) for _ in range(2))
    with there.session_transaction() as session:
        del session["_since"]  # signed in before this version
    assert _signed_in(there)
    assert _change(here).status_code == 302
    assert _signed_in(here) and not _signed_in(there)
    assert db.verify_user("kim", NEW) and not db.verify_user("kim", OLD)


@pytest.mark.parametrize(
    "fields, text",
    [
        ({"current": "wrong"}, "current password is wrong"),
        ({"confirm": "other"}, "do not match"),
        ({"password": "x", "confirm": "x"}, "at least 8"),
    ],
)
def test_what_keeps_the_old_password(auth_app, users, fields, text):
    client = _login(auth_app, "kim", OLD)
    assert text in _change(client, **fields).get_data(as_text=True)
    assert db.verify_user("kim", OLD)


def test_the_old_password_cannot_be_guessed_here(auth_app, users):
    client = _login(auth_app, "kim", OLD)
    for _ in range(40):
        page = _change(client, current="wrong").get_data(as_text=True)
    assert "Too many" in page
    _change(client)
    assert db.verify_user("kim", OLD)


def test_an_account_from_elsewhere_has_no_password_here(auth_app, users):
    user = db.find_or_create_sso_user("1", "https://sso", "sam")
    client = auth_app.test_client()
    with client.session_transaction() as session:
        session.update(user_id=user["id"], user_name="sam", user_role="user")
    page = client.get("/account").get_data(as_text=True)
    assert "another service" in page and 'name="current"' not in page
    assert not db.set_password(user["id"], NEW)


def test_only_an_admin_resets_passwords(auth_app, users):
    kim, boss = _login(auth_app, "kim", OLD), _login(auth_app, "boss", OLD)
    url = f"/admin/api/users/{users}/password"
    assert kim.put(url, json={"password": NEW}).status_code == 403
    assert boss.put(url, json={"password": "x"}).status_code == 400
    assert boss.put(url, json=["x"]).status_code == 400
    assert boss.put(url, json={"password": NEW}).status_code == 200
    assert not _signed_in(kim) and db.verify_user("kim", NEW)
    missing = "/admin/api/users/999/password"
    assert boss.put(missing, json={"password": NEW}).status_code == 404


def test_the_bell_offers_a_retry_to_the_owner_only(auth_app, users, queue_item):
    failed, partly, other = (queue_item(n, ["a", "b"]) for n in ("A", "B", "C"))
    with db.session() as conn:
        conn.execute("UPDATE download_queue SET username = 'kim'")
        conn.execute(
            "UPDATE download_queue SET username = 'boss' WHERE id = ?", (other,)
        )
    db.update_queue_errors(partly, [{"url": "a", "error": "x"}])
    db.set_queue_status(failed, "failed")
    db.set_queue_status(partly, "completed")
    db.set_queue_status(other, "failed")

    def offered(name):
        events = _login(auth_app, name, OLD).get("/api/notifications").get_json()
        assert not any("owner" in event for event in events["events"])
        return {e["again"] for e in events["events"] if "again" in e}

    mine = {f"/api/queue/{failed}/retry", f"/api/queue/{partly}/resume"}
    assert offered("kim") == mine
    assert offered("boss") == mine | {f"/api/queue/{other}/retry"}
    kim = _login(auth_app, "kim", OLD)
    assert all(kim.post(url, json={}).status_code == 200 for url in mine)


def test_subtitles_until_the_dub_is_out(client, monkeypatch):
    episodes = [f"{SHOW}/staffel-1/episode-{n}" for n in (1, 2, 3)]
    out = {"German Dub": episodes[:1], "German Sub": episodes}
    monkeypatch.setattr(
        watchlist, "available_episodes", lambda url, lang: ("Show", "", out[lang])
    )
    monkeypatch.setattr("aniworld_plus.web.completeness._pace", lambda *a: None)
    monkeypatch.setattr(watchlist, "_push", lambda *a: None)
    monkeypatch.setattr(watchlist, "start_check", lambda *a: True)
    entry = watchlist.add(SHOW, "Show")
    url = f"/api/watchlist/{entry['id']}"

    def queued():
        watchlist.check_entry(watchlist.get(SHOW))
        return [
            (item["language"], json.loads(item["episodes"])) for item in db.get_queue()
        ]

    dub = ("German Dub", episodes[:1])
    assert queued() == [dub]
    assert client.put(url, json={"meanwhile": 1}).status_code == 400
    assert client.put("/api/watchlist/99", json={"meanwhile": True}).status_code == 404
    assert client.put(url, json={"meanwhile": True}).status_code == 200
    assert queued() == [dub, ("German Sub", episodes[1:])]
    assert len(queued()) == 2  # not again while they wait
    out["German Dub"] = episodes[:2]
    assert ("German Dub", episodes[1:2]) in queued()


def test_the_room_an_episode_needs(client, monkeypatch, tmp_path):
    ask = f"/api/download/size?url={SHOW}"
    monkeypatch.setenv("ANIWORLD_MIN_FREE_GB", "1")
    monkeypatch.setattr(paths, "base_for", lambda path_id=None: tmp_path)
    disk = {"path": str(tmp_path), "free": 3 * 1024**3}
    monkeypatch.setattr(diskwatch, "snapshot", lambda: {"locations": [disk]})
    assert client.get(ask).get_json() == {"episode": None, "free": 2 * 1024**3}
    for number, size in enumerate((10, 20, 900), 1):
        file = tmp_path / f"{number}.mkv"
        file.write_bytes(b"x" * size)
        item = {"id": number, "title": "Show", "language": "German Dub"}
        item |= {"provider": "VOE", "series_url": SHOW}
        history.record(
            queue_id=number, item=item, episode_url=SHOW, status="ok", path=file
        )
    assert client.get(ask).get_json()["episode"] == 20
    assert client.get(ask.replace("show", "new")).get_json()["episode"] is None
    assert client.get("/api/download/size").status_code == 400
