"""Download requests: users ask, admins decide; Jellyfin accounts may sign in."""

import json

import pytest

from aniworld_plus.web import db
from aniworld_plus.web import requests as download_requests

URL = "https://aniworld.to/anime/stream/frieren"
BODY = {
    "episodes": [f"{URL}/staffel-1/episode-1", f"{URL}/staffel-1/episode-2"],
    "title": "Frieren",
    "series_url": URL,
    "language": "German Dub",
    "provider": "VOE",
}


def _login(client, user_id, name, role):
    with client.session_transaction() as s:
        s["user_id"] = user_id
        s["user_name"] = name
        s["user_role"] = role
        s["_role_checked"] = 9e12


@pytest.fixture
def people(auth_client):
    admin = db.create_user("chef", "geheim1234", "admin")
    user = db.create_user("amy", "geheim1234", "user")
    return auth_client, admin, user


def test_a_user_download_becomes_a_request(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    res = client.post("/api/download", json=BODY)
    assert res.status_code == 202 and res.get_json()["requested"]
    assert not db.get_queue()
    rows = download_requests.listing()
    assert (
        len(rows) == 1 and rows[0]["status"] == "pending" and rows[0]["episodes"] == 2
    )


def test_a_second_request_for_the_same_series_is_merged(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    client.post("/api/download", json=BODY)
    more = {
        **BODY,
        "episodes": [f"{URL}/staffel-1/episode-2", f"{URL}/staffel-1/episode-3"],
    }
    client.post("/api/download", json=more)
    rows = download_requests.listing()
    assert len(rows) == 1 and rows[0]["episodes"] == 3


def test_an_admin_approves_and_the_request_follows_the_queue(people, monkeypatch):
    client, admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    request_id = client.post("/api/download", json=BODY).get_json()["requested"]
    # a user cannot decide
    assert (
        client.post(f"/api/requests/{request_id}/approve", json={}).status_code == 403
    )
    _login(client, admin, "chef", "admin")
    res = client.post(f"/api/requests/{request_id}/approve", json={})
    assert res.status_code == 200
    queue_id = res.get_json()["queue_id"]
    item = db.get_queue_item(queue_id)
    assert item["username"] == "amy"
    assert download_requests.get(request_id)["status"] == "approved"
    db.set_queue_status(queue_id, "completed")
    download_requests.refresh()
    assert download_requests.get(request_id)["status"] == "available"


def test_a_declined_request_keeps_its_reason(people, monkeypatch):
    client, admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    request_id = client.post("/api/download", json=BODY).get_json()["requested"]
    _login(client, admin, "chef", "admin")
    assert (
        client.post(
            f"/api/requests/{request_id}/decline", json={"reason": "gibt's schon"}
        ).status_code
        == 200
    )
    _login(client, user, "amy", "user")
    rows = client.get("/api/requests").get_json()["requests"]
    assert rows[0]["status"] == "declined" and rows[0]["reason"] == "gibt's schon"


def test_users_see_only_their_own_requests(people, monkeypatch):
    client, _admin, user = people
    other = db.create_user("bob", "geheim1234", "user")
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, other, "bob", "user")
    client.post("/api/download", json=BODY)
    _login(client, user, "amy", "user")
    assert client.get("/api/requests?scope=all").get_json()["requests"] == []


def test_auto_approve_queues_directly(people, monkeypatch):
    client, admin, user = people
    _login(client, admin, "chef", "admin")
    assert (
        client.put(
            f"/admin/api/users/{user}/auto-approve", json={"enabled": True}
        ).status_code
        == 200
    )
    monkeypatch.setattr("aniworld_plus.web.worker.ensure_started", lambda: None)
    _login(client, user, "amy", "user")
    res = client.post("/api/download", json=BODY)
    assert res.status_code == 200 and res.get_json()["queue_id"]


def test_the_weekly_limit(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    monkeypatch.setenv("ANIWORLD_REQUEST_LIMIT", "1")
    _login(client, user, "amy", "user")
    assert client.post("/api/download", json=BODY).status_code == 202
    other = {
        **BODY,
        "series_url": URL + "-2",
        "episodes": [URL + "-2/staffel-1/episode-1"],
    }
    assert client.post("/api/download", json=other).status_code == 429


def test_a_user_withdraws_an_open_request(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    request_id = client.post("/api/download", json=BODY).get_json()["requested"]
    assert client.delete(f"/api/requests/{request_id}").status_code == 200
    assert download_requests.listing() == []


def test_without_login_downloads_stay_direct(client, monkeypatch):
    monkeypatch.setattr("aniworld_plus.web.worker.ensure_started", lambda: None)
    res = client.post("/api/download", json=BODY)
    assert res.status_code == 200 and res.get_json()["queue_id"]


class _Resp:
    def __init__(self, data):
        self._data = json.dumps(data).encode()

    def read(self, *a):
        return self._data

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_a_jellyfin_account_signs_in(auth_app, monkeypatch):
    from aniworld_plus.web import auth

    db.create_user("chef", "geheim1234", "admin")
    monkeypatch.setenv("ANIWORLD_JELLYFIN_URL", "http://jellyfin.test:8096")
    calls = []

    def fake_open(req, timeout=None):
        calls.append(req.full_url)
        if req.full_url.endswith("/Users/AuthenticateByName"):
            return _Resp(
                {
                    "User": {
                        "Id": "abc",
                        "Name": "Amy W",
                        "Policy": {"IsAdministrator": False},
                    },
                    "AccessToken": "t",
                    "ServerId": "srv",
                }
            )
        return _Resp({})

    monkeypatch.setattr("urllib.request.urlopen", fake_open)
    with auth_app.test_request_context():
        user = auth._jellyfin_user("amy", "pw")
    assert user["username"] == "Amy_W" and user["role"] == "user"
    assert any(u.endswith("/Sessions/Logout") for u in calls)


def test_a_wrong_jellyfin_password_is_refused(auth_app, monkeypatch):
    import urllib.error

    from aniworld_plus.web import auth

    monkeypatch.setenv("ANIWORLD_JELLYFIN_URL", "http://jellyfin.test:8096")

    def refuse(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with auth_app.test_request_context():
        assert auth._jellyfin_user("amy", "falsch") is None


def test_episodes_of_another_series_are_refused(people):
    client, _admin, user = people
    _login(client, user, "amy", "user")
    body = {**BODY, "episodes": ["https://hanime.example/x/episode-1"]}
    assert client.post("/api/download", json=body).status_code == 400


def test_a_foreign_poster_is_dropped(people, monkeypatch):
    client, admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    client.post("/api/download", json={**BODY, "poster": "/logout"})
    _login(client, admin, "chef", "admin")
    assert client.get("/api/requests").get_json()["requests"][0]["poster"] is None


def test_a_retried_request_shows_loading_again(people, monkeypatch):
    client, admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    request_id = client.post("/api/download", json=BODY).get_json()["requested"]
    _login(client, admin, "chef", "admin")
    queue_id = client.post(f"/api/requests/{request_id}/approve", json={}).get_json()[
        "queue_id"
    ]
    db.set_queue_status(queue_id, "failed")
    download_requests.refresh()
    assert download_requests.get(request_id)["status"] == "failed"
    db.set_queue_status(queue_id, "queued")
    download_requests.refresh()
    assert download_requests.get(request_id)["status"] == "approved"


def test_a_removed_queue_item_is_not_called_available(people, monkeypatch):
    client, admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    request_id = client.post("/api/download", json=BODY).get_json()["requested"]
    _login(client, admin, "chef", "admin")
    queue_id = client.post(f"/api/requests/{request_id}/approve", json={}).get_json()[
        "queue_id"
    ]
    db.remove_from_queue(queue_id)
    download_requests.refresh()
    assert download_requests.get(request_id)["status"] == "closed"


def test_a_decided_request_cannot_be_approved_twice(people, monkeypatch):
    client, admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    request_id = client.post("/api/download", json=BODY).get_json()["requested"]
    _login(client, admin, "chef", "admin")
    assert (
        client.post(f"/api/requests/{request_id}/approve", json={}).status_code == 200
    )
    assert (
        client.post(f"/api/requests/{request_id}/approve", json={}).status_code == 409
    )


def test_a_read_key_cannot_list_requests(auth_client):
    from aniworld_plus.web import apikeys

    raw = apikeys.generate()
    db.create_api_key("x", apikeys.hash_key(raw), raw[:8], "read")
    assert (
        auth_client.get("/api/requests", headers={"X-API-Key": raw}).status_code == 403
    )


def _item(username, status="queued"):
    queue_id = db.add_to_queue(
        "T", URL, [URL + "/staffel-1/episode-1"], "German Dub", "VOE", username=username
    )
    if status != "queued":
        db.set_queue_status(queue_id, status)
    return queue_id


def test_users_manage_only_their_own_downloads(people):
    client, admin, user = people
    mine, other, auto = _item("amy"), _item("bob"), _item(None)
    _login(client, user, "amy", "user")
    for queue_id in (other, auto):
        assert client.delete(f"/api/queue/{queue_id}").status_code == 403
        for action in ("cancel", "force-cancel", "retry", "resume", "unpark"):
            assert (
                client.post(f"/api/queue/{queue_id}/{action}", json={}).status_code
                == 403
            )
        for action in ("click", "skip"):
            assert (
                client.post(f"/api/captcha/{queue_id}/{action}", json={}).status_code
                == 403
            )
        assert client.get(f"/api/captcha/{queue_id}/screenshot").status_code == 403
    rows = client.get("/api/queue?limit=10").get_json()["items"]
    assert {r["id"]: r["can_manage"] for r in rows} == {
        mine: True,
        other: False,
        auto: False,
    }
    assert client.post(f"/api/queue/{mine}/cancel", json={}).status_code == 200
    # an admin may do all of it
    _login(client, admin, "chef", "admin")
    assert client.post(f"/api/queue/{other}/cancel", json={}).status_code == 200


def test_order_and_clearing_are_for_admins(people):
    client, _admin, user = people
    mine = _item("amy")
    _login(client, user, "amy", "user")
    assert (
        client.post(f"/api/queue/{mine}/move", json={"direction": "up"}).status_code
        == 403
    )
    assert client.delete("/api/queue/completed").status_code == 403


def test_a_user_cannot_undo_a_cancellation(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr("aniworld_plus.web.worker.ensure_started", lambda: None)
    mine = _item("amy", "cancelled")
    _login(client, user, "amy", "user")
    assert client.post(f"/api/queue/{mine}/retry", json={}).status_code == 403
    db.set_auto_approve(user, True)
    assert client.post(f"/api/queue/{mine}/retry", json={}).status_code == 200


def test_without_login_every_item_is_open(client):
    queue_id = _item("bob")
    assert client.post(f"/api/queue/{queue_id}/cancel", json={}).status_code == 200


def test_jellyfin_decides_the_role_on_every_login(auth_app, monkeypatch):
    from aniworld_plus.web import auth

    db.create_user("chef", "geheim1234", "admin")
    monkeypatch.setenv("ANIWORLD_JELLYFIN_URL", "http://jellyfin.test:8096")
    state = {"admin": True}

    def fake_open(req, timeout=None):
        policy = {"IsAdministrator": state["admin"]}
        return _Resp(
            {"User": {"Id": "abc", "Name": "sven", "Policy": policy}, "ServerId": "s"}
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_open)
    with auth_app.test_request_context():
        assert auth._jellyfin_user("sven", "pw")["role"] == "admin"
        state["admin"] = False
        assert auth._jellyfin_user("sven", "pw")["role"] == "user"


@pytest.mark.parametrize(
    ("series", "episode", "ok"),
    [
        (URL, URL + "/staffel-1/episode-1", True),
        (URL, URL + "/filme/film-1", True),
        (URL, URL + "/../one-piece/staffel-1/episode-1", False),
        (URL, URL + "-2/staffel-1/episode-1", False),
        (
            "https://s.to/serie/dark",
            "https://serienstream.to/serie/dark/staffel-1/episode-1",
            True,
        ),
        (
            "https://megakino33.com/serials/1-x.html",
            "https://megakino33.com/serials/1-x.html#mkep=3",
            True,
        ),
        (
            "https://megakino33.com/serials/1-x.html",
            "https://megakino33.com/serials/2-y.html#mkep=3",
            False,
        ),
        (
            "https://kinox.to/Stream/Dark.html",
            "https://kinox.to/Stream/Dark.html?s=1&e=2",
            True,
        ),
        (
            "https://moflix-stream.xyz/titles/12/dark",
            "https://moflix-stream.xyz/titles/12/season/1/episodes/2",
            True,
        ),
        (
            "https://moflix-stream.xyz/titles/12/dark",
            "https://moflix-stream.xyz/titles/123/season/1/episodes/2",
            False,
        ),
        ("https://bs.to/serie/Dark", "https://bs.to/serie/Dark/1/1-Start/de", True),
        (
            "https://mangafire.to/title/ab1-x",
            "https://mangafire.to/title/ab1-x/chapter/3",
            True,
        ),
        ("https://filmo.to/movies/x-1", "https://filmo.to/movies/x-1", True),
        ("https://example.com/x", "https://example.com/x/1", False),
    ],
)
def test_which_episodes_belong_to_a_series(series, episode, ok):
    data = {"series_url": series, "title": "T"}
    if ok:
        assert download_requests._clean(data, [episode])["title"] == "T"
    else:
        with pytest.raises(download_requests.RequestError):
            download_requests._clean(data, [episode])


def test_a_half_done_approval_opens_again(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    request_id = client.post("/api/download", json=BODY).get_json()["requested"]
    with db.session() as conn:
        conn.execute(
            "UPDATE homelab_requests SET status = 'approved', decided_at = '2020-01-01 00:00:00'"
        )
    download_requests.refresh()
    assert download_requests.get(request_id)["status"] == "pending"


def test_every_raised_text_is_a_known_one():
    """A new RequestError text must be listed, or the user sees a vague one."""
    import re
    from pathlib import Path

    base = Path(download_requests.__file__).parent
    source = (base / "requests.py").read_text(encoding="utf-8")
    texts = re.findall(r'raise RequestError\(\s*"([^"]+)"', source)
    assert texts and set(texts) <= set(download_requests.PUBLIC_ERRORS)
    for text in (
        *texts,
        f"At most {download_requests.MAX_OPEN_PER_USER} open requests",
    ):
        assert (
            download_requests.public_error(download_requests.RequestError(text)) == text
        )
    leak = download_requests.public_error(ValueError("/root/secret"))
    assert "secret" not in leak


def _ask(client, *numbers):
    episodes = [f"{URL}/staffel-1/episode-{n}" for n in numbers]
    return client.post("/api/download", json={**BODY, "episodes": episodes}).get_json()


def test_a_few_episodes_a_day_need_nobody(people, monkeypatch):
    client, admin, user = people
    pushed = []
    monkeypatch.setattr(download_requests, "_push", lambda *texts: pushed.append(texts))
    monkeypatch.setattr(download_requests, "_pushed", {})
    monkeypatch.setenv("ANIWORLD_REQUEST_FREE_EPISODES", "3")
    _login(client, user, "amy", "user")
    assert _ask(client, 1, 2)["through"] is True
    assert len(db.get_queue()) == 1 and not pushed
    # many small ones do not get around it
    assert _ask(client, 3, 4)["through"] is False
    assert len(db.get_queue()) == 1 and len(pushed) == 1
    assert client.get("/api/requests").get_json()["people"] == []
    with db.session() as conn:
        conn.execute(
            "UPDATE homelab_requests SET decided_at = datetime('now', '-2 days')"
            " WHERE decided_by = '*'"
        )
        conn.execute("DELETE FROM homelab_requests WHERE status = 'pending'")
    assert _ask(client, 5)["through"] is True
    _login(client, admin, "chef", "admin")
    seen = client.get("/api/requests").get_json()["people"]
    assert seen == [{"username": "amy", "requests": 2, "episodes": 3, "open": 0}]


def test_only_what_is_loaded_counts(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    monkeypatch.setenv("ANIWORLD_REQUEST_FREE_EPISODES", "4")
    _login(client, user, "amy", "user")
    assert _ask(client, 1, 2)["through"] and _ask(client, 1, 3)["through"]
    # too many wait, but do not hold up what still fits
    assert not _ask(client, 5, 6)["through"]
    assert _ask(client, 5, 4)["through"], "only 4 is new, 5 waits already"
    assert not _ask(client, 7)["through"]
    waiting = download_requests.listing(status="pending")
    assert [row["episodes"] for row in waiting] == [3]


def test_an_address_in_capitals_is_looked_at():
    row = {"payload": '{"episodes": ["https://HANIME.tv/videos/hentai/x"]}'}
    assert download_requests._public(row)["look"]


def test_what_cannot_be_queued_stays_open(people, monkeypatch):
    client, _admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda *texts: None)
    _login(client, user, "amy", "user")
    assert _ask(client, 1)["through"] is False, "off unless somebody sets it"
    monkeypatch.setenv("ANIWORLD_REQUEST_FREE_EPISODES", "9")

    def broken(*args):
        raise RuntimeError("x")

    from aniworld_plus.web.views import api_queue

    monkeypatch.setattr(api_queue, "enqueue_request", broken)
    body = {**BODY, "language": "German Sub"}
    assert client.post("/api/download", json=body).get_json()["through"] is False
    assert {r["status"] for r in download_requests.listing()} == {"pending"}


def test_the_free_episodes_are_a_number(client, monkeypatch, tmp_path):
    from aniworld_plus.web import settings_store

    monkeypatch.setattr(settings_store, "ANIWORLD_CONFIG_DIR", tmp_path)
    monkeypatch.setenv("ANIWORLD_REQUEST_FREE_EPISODES", "0")
    put = client.put
    assert put("/api/settings", json={"request_free": "-1"}).status_code == 400
    assert put("/api/settings", json={"request_free": 5}).status_code == 200
    assert client.get("/api/settings").get_json()["request_free"] == 5
