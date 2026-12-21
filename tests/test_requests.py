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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
    _login(client, user, "amy", "user")
    client.post("/api/download", json={**BODY, "poster": "/logout"})
    _login(client, admin, "chef", "admin")
    assert client.get("/api/requests").get_json()["requests"][0]["poster"] is None


def test_a_retried_request_shows_loading_again(people, monkeypatch):
    client, admin, user = people
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
    monkeypatch.setattr(download_requests, "_push", lambda text: None)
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
