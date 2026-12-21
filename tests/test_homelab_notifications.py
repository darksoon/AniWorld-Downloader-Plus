"""The bell in the app bar and its /api/notifications feed."""

import json
import shutil

import pytest

from aniworld_plus.web import completeness, db, history, queue_pause
from aniworld_plus.web.views import api_notifications

REAL_SYSTEM_EVENTS = api_notifications._system_events


@pytest.fixture(autouse=True)
def quiet_system(monkeypatch):
    """No disk or worker events unless a test asks for them."""
    monkeypatch.setattr(api_notifications, "_system_events", list)
    monkeypatch.setattr(queue_pause, "blocked", lambda now=None: None)
    monkeypatch.setattr(completeness, "state", lambda: {"report": None})
    # other tests may have recorded a saved-login fallback in this process
    from aniworld_plus.models.common import http

    monkeypatch.setattr(http, "_saved_login_fallbacks", {})


def _finish(queue_id, status="completed", errors=None, completed_at=None):
    with db.session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = ?, errors = ?, "
            "completed_at = COALESCE(?, datetime('now')) WHERE id = ?",
            (status, json.dumps(errors or []), completed_at, queue_id),
        )


def _history_row(title, status, finished_at, queue_id=None):
    history._ensure()
    with db.session() as conn:
        conn.execute(
            "INSERT INTO homelab_download_history (queue_id, title, status, finished_at)"
            " VALUES (?, ?, ?, ?)",
            (queue_id, title, status, finished_at),
        )


def _events(client, **params):
    response = client.get("/api/notifications", query_string=params)
    assert response.status_code == 200
    return response.get_json()["events"]


def _episodes(n, slug="dandadan"):
    return [
        f"https://aniworld.to/anime/stream/{slug}/staffel-1/episode-{i}"
        for i in range(1, n + 1)
    ]


# ---------------------------------------------------------------------------
# Event building
# ---------------------------------------------------------------------------
def test_a_finished_item_says_how_many_episodes_came_in(client, queue_item):
    queue_id = queue_item("Dandadan", episodes=_episodes(12))
    _finish(queue_id)
    [event] = _events(client)
    assert event["id"] == f"dl:{queue_id}"
    assert event["kind"] == "done"
    assert event["text"] == "Dandadan · 12 episodes downloaded"
    assert event["params"] == {"title": "Dandadan", "ok": 12, "failed": 0}
    assert event["link"] == "/history"
    assert event["time"].endswith("Z")


def test_failed_episodes_make_a_partial_event_that_links_to_the_queue(
    client, queue_item
):
    episodes = _episodes(12, "mob")
    queue_id = queue_item("Mob", episodes=episodes)
    _finish(queue_id, errors=[{"url": u, "error": "429"} for u in episodes[:3]])
    [event] = _events(client)
    assert event["kind"] == "partial"
    assert event["params"]["ok"] == 9
    assert event["params"]["failed"] == 3
    assert event["link"] == "/queue"


def test_a_failed_item_is_a_failure(client, queue_item):
    queue_id = queue_item("Gone", episodes=_episodes(2, "gone"))
    _finish(queue_id, status="failed", errors=[{"url": "x", "error": "boom"}])
    [event] = _events(client)
    assert event["kind"] == "failed"


def test_history_counts_win_over_the_episode_total(client, queue_item):
    queue_id = queue_item("Frieren", episodes=_episodes(4, "frieren"))
    _finish(queue_id)
    for status in ("ok", "ok", "present", "present"):
        _history_row("Frieren", status, "2026-12-01 10:00:00", queue_id)
    [event] = _events(client)
    assert event["params"]["ok"] == 2


def test_a_parked_item_waits_for_a_captcha(client, queue_item):
    queue_id = queue_item("Solo Leveling", episodes=_episodes(1, "solo"))
    with db.session() as conn:
        conn.execute("UPDATE download_queue SET parked = 1 WHERE id = ?", (queue_id,))
    [event] = _events(client)
    assert event["id"] == f"parked:{queue_id}"
    assert event["kind"] == "captcha"
    assert event["ongoing"] is True
    assert event["link"] == "/queue"


def test_a_running_captcha_links_into_the_solve_viewer(client, queue_item):
    queue_id = queue_item("Kinox", episodes=_episodes(1, "kinox"))
    with db.session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = 'running', started_at = datetime('now'),"
            " captcha_url = 'https://example.invalid/c' WHERE id = ?",
            (queue_id,),
        )
    [event] = _events(client)
    assert event["link"] == f"/queue#captcha={queue_id}"


def test_waiting_and_running_items_are_not_news(client, queue_item):
    queue_item("Waiting")
    running = queue_item("Running")
    with db.session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = 'running' WHERE id = ?", (running,)
        )
    _history_row("Running", "ok", "2099-01-01 00:00:00", running)
    assert _events(client) == []


def test_cleared_items_still_show_from_the_history(client):
    from datetime import UTC, datetime, timedelta

    when = (datetime.now(UTC) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    for status in ("ok", "ok", "failed", "retry"):
        _history_row("Dandadan", status, when, queue_id=77)
    [event] = _events(client)
    assert event["id"] == "dl:77"
    assert event["params"] == {"title": "Dandadan", "ok": 2, "failed": 1}


def test_old_history_is_left_out(client):
    _history_row("Ancient", "ok", "2001-01-01 00:00:00", queue_id=5)
    assert _events(client) == []


def test_pause_throttle_and_library_events(client, monkeypatch):
    monkeypatch.setattr(
        queue_pause,
        "blocked",
        lambda now=None: {"reason": "throttle", "until": 2_000_000_000, "site": "VOE"},
    )
    monkeypatch.setattr(
        completeness,
        "state",
        lambda: {
            "report": {
                "finished_at": "2026-12-17T10:45:50+00:00",
                "checked": 5,
                "incomplete": 3,
                "missing_episodes": 92,
            }
        },
    )
    kinds = {e["kind"]: e for e in _events(client)}
    assert kinds["throttle"]["params"]["site"] == "VOE"
    assert kinds["library_missing"]["params"] == {
        "missing": 92,
        "titles": 3,
        "checked": 5,
    }
    assert kinds["library_missing"]["time"] == "2026-12-17T10:45:50Z"


def test_a_closed_download_window_is_not_news(client, monkeypatch):
    monkeypatch.setattr(
        queue_pause, "blocked", lambda now=None: {"reason": "window", "until": 1}
    )
    assert _events(client) == []


def test_low_disk_space_is_reported(client, monkeypatch):
    from aniworld_plus.web import disk_guard, library, worker

    monkeypatch.setattr(api_notifications, "_system_events", REAL_SYSTEM_EVENTS)
    monkeypatch.setattr(worker, "is_alive", lambda: True)
    monkeypatch.setattr(
        library,
        "list_locations",
        lambda: {"locations": [{"label": "Pool", "path": "/x", "exists": True}]},
    )
    monkeypatch.setattr(disk_guard, "free_bytes", lambda path: 1024**3)
    monkeypatch.setattr(disk_guard, "min_free_bytes", lambda: 5 * 1024**3)
    [event] = _events(client)
    assert event["id"] == "disk:low:Pool"
    assert event["params"] == {"label": "Pool", "gb": 1.0}


# ---------------------------------------------------------------------------
# Ordering and limit
# ---------------------------------------------------------------------------
def test_ongoing_states_first_then_newest_first(client, queue_item, monkeypatch):
    monkeypatch.setattr(
        queue_pause, "blocked", lambda now=None: {"reason": "manual", "until": None}
    )
    old = queue_item("Old", episodes=_episodes(1, "old"))
    new = queue_item("New", episodes=_episodes(1, "new"))
    _finish(old, completed_at="2026-12-01 08:00:00")
    _finish(new, completed_at="2026-12-02 08:00:00")
    ids = [e["id"] for e in _events(client)]
    assert ids == ["pause:manual", f"dl:{new}", f"dl:{old}"]


def test_the_list_is_cut_to_the_limit(client, queue_item):
    for i in range(40):
        queue_id = queue_item(f"Show {i}", episodes=_episodes(1, f"s{i}"))
        _finish(queue_id, completed_at=f"2026-12-01 08:{i:02d}:00")
    events = _events(client)
    assert len(events) == api_notifications.DEFAULT_LIMIT
    assert events[0]["params"]["title"] == "Show 39"
    assert len(_events(client, limit=5)) == 5
    assert len(_events(client, limit=999)) <= api_notifications.MAX_LIMIT


def test_a_bad_limit_is_refused(client):
    assert client.get("/api/notifications?limit=lots").status_code == 400


def test_ids_are_unique(client, queue_item):
    queue_id = queue_item("Twice", episodes=_episodes(2, "twice"))
    _finish(queue_id)
    _history_row("Twice", "ok", "2099-01-01 00:00:00", queue_id)
    ids = [e["id"] for e in _events(client)]
    assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# Auth: the same wall as every other API
# ---------------------------------------------------------------------------
def _login(client, username, password="hunter2hunter2"):
    return client.post("/login", data={"username": username, "password": password})


def test_anonymous_callers_get_nothing_when_auth_is_on(auth_client, queue_item):
    db.create_user("root", "hunter2hunter2", role="admin")
    _finish(queue_item("Secret", episodes=_episodes(1, "secret")))
    response = auth_client.get("/api/notifications")
    assert response.status_code == 401
    assert b"Secret" not in response.data


def test_a_bad_api_key_gets_nothing(client):
    from aniworld_plus.web import apikeys

    response = client.get("/api/notifications", headers={apikeys.HEADER: "aw_nope"})
    assert response.status_code == 401


def test_a_read_key_may_read_the_bell(client, api_key):
    from aniworld_plus.web import apikeys

    raw, _ = api_key(scope="read")
    response = client.get("/api/notifications", headers={apikeys.HEADER: raw})
    assert response.status_code == 200


def test_plain_users_do_not_see_the_library_report(auth_client, monkeypatch):
    db.create_user("root", "hunter2hunter2", role="admin")
    db.create_user("bob", "hunter2hunter2")
    monkeypatch.setattr(
        completeness,
        "state",
        lambda: {
            "report": {
                "finished_at": "2026-12-17T10:45:50+00:00",
                "checked": 1,
                "incomplete": 1,
                "missing_episodes": 4,
            }
        },
    )
    _login(auth_client, "bob")
    assert _events(auth_client) == []
    auth_client.get("/logout")
    _login(auth_client, "root")
    assert [e["kind"] for e in _events(auth_client)] == ["library_missing"]


# ---------------------------------------------------------------------------
# The app bar markup
# ---------------------------------------------------------------------------
def test_the_bell_and_a_neutral_menu_without_auth(client):
    html = client.get("/queue").get_data(as_text=True)
    assert 'id="notifBtn"' in html
    assert 'aria-controls="notifPanel"' in html
    assert "mf/notifications.js" in html
    assert 'id="accountMenu"' in html
    assert "app-avatar-anon" in html
    assert "/logout" not in html
    assert "github.com" in html


def test_the_account_menu_of_a_signed_in_admin(auth_client):
    db.create_user("root", "hunter2hunter2", role="admin")
    _login(auth_client, "root")
    html = auth_client.get("/queue").get_data(as_text=True)
    assert 'data-account-name="root"' in html
    assert "/settings#api" in html
    assert "/logout" in html


def test_a_plain_user_gets_no_admin_links(auth_client):
    db.create_user("root", "hunter2hunter2", role="admin")
    db.create_user("bob", "hunter2hunter2")
    _login(auth_client, "bob")
    html = auth_client.get("/queue").get_data(as_text=True)
    assert 'data-account-name="bob"' in html
    assert "/settings#api" not in html
    assert "/logout" in html


# ---------------------------------------------------------------------------
# /api/storage (sidebar widget)
# ---------------------------------------------------------------------------
@pytest.fixture
def fresh_storage():
    """Disks are measured inline in tests (see conftest), nothing to reset."""


def test_storage_reports_used_and_total_of_the_download_target(
    client, fresh_storage, monkeypatch, tmp_path
):
    from collections import namedtuple

    from aniworld_plus.web import paths

    usage = namedtuple("usage", "total used free")
    seen = []

    def fake_usage(path):
        seen.append(path)
        return usage(500 * 1024**3, 0, 75 * 1024**3)

    monkeypatch.setattr(paths, "default_download_path", lambda: tmp_path / "new")
    monkeypatch.setattr(shutil, "disk_usage", fake_usage)
    body = client.get("/api/storage").get_json()
    assert body["storage"] == {
        "total_bytes": 500 * 1024**3,
        "used_bytes": 425 * 1024**3,
        "free_bytes": 75 * 1024**3,
        "percent": 85.0,
        "low": False,
    }
    # a target that does not exist yet is measured at its nearest parent
    assert set(seen) == {tmp_path}
    assert "path" not in body["storage"]


def test_storage_flags_low_space_with_the_min_free_setting(
    client, fresh_storage, monkeypatch, tmp_path
):
    from collections import namedtuple

    from aniworld_plus.web import paths

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(paths, "default_download_path", lambda: tmp_path)
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda path: usage(500 * 1024**3, 0, 20 * 1024**3),
    )
    monkeypatch.setenv("ANIWORLD_MIN_FREE_GB", "50")
    assert client.get("/api/storage").get_json()["storage"]["low"] is True
    monkeypatch.setenv("ANIWORLD_MIN_FREE_GB", "10")
    assert client.get("/api/storage").get_json()["storage"]["low"] is False
    # 0 switches the guard off, so nothing is ever "low"
    monkeypatch.setenv("ANIWORLD_MIN_FREE_GB", "0")
    assert client.get("/api/storage").get_json()["storage"]["low"] is False


def test_storage_cache_follows_a_new_download_path(
    client, fresh_storage, monkeypatch, tmp_path
):
    from collections import namedtuple

    from aniworld_plus.web import paths

    usage = namedtuple("usage", "total used free")
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    sizes = {str(first): 100 * 1024**3, str(second): 900 * 1024**3}
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda path: usage(sizes[str(path)], 0, 10 * 1024**3),
    )
    target = {"path": first}
    monkeypatch.setattr(paths, "default_download_path", lambda: target["path"])
    body = client.get("/api/storage").get_json()
    assert body["storage"]["total_bytes"] == 100 * 1024**3
    # a saved new path must not wait for the cache to run out
    target["path"] = second
    body = client.get("/api/storage").get_json()
    assert body["storage"]["total_bytes"] == 900 * 1024**3


def test_storage_is_none_when_the_disk_cannot_be_read(
    client, fresh_storage, monkeypatch
):
    def broken(path):
        raise OSError("stale file handle")

    monkeypatch.setattr(shutil, "disk_usage", broken)
    assert client.get("/api/storage").get_json() == {"storage": None}


def test_storage_needs_a_login_when_auth_is_on(auth_client):
    response = auth_client.get("/api/storage")
    assert response.status_code in (401, 302)


def test_a_saved_login_without_hosters_is_reported_once_a_day(client, monkeypatch):
    from aniworld_plus.models.common import http

    monkeypatch.setattr(http, "_saved_login_fallbacks", {})
    assert not [e for e in _events(client) if e["kind"] == "login"]

    http._record_saved_login_fallback("serienstream.to")
    http._record_saved_login_fallback("serienstream.to")
    events = [e for e in _events(client) if e["kind"] == "login"]
    assert len(events) == 1
    event = events[0]
    assert event["id"].startswith("login:serienstream.to:")
    assert event["params"]["setting"] == "ANIWORLD_SERIENSTREAM_REMEMBER_TOKEN"
    assert event["params"]["count"] == 2
    assert "Renew the token" in event["text"]


def test_an_old_saved_login_fallback_is_no_longer_news(monkeypatch):
    from aniworld_plus.models.common import http

    monkeypatch.setattr(
        http,
        "_saved_login_fallbacks",
        {"aniworld.to": {"count": 1, "first": 1000.0, "last": 1000.0}},
    )
    assert api_notifications._login_events(now=1000.0 + 3600)
    assert not api_notifications._login_events(now=1000.0 + 2 * 86400)


def test_the_saved_login_fallback_is_recorded(monkeypatch):
    from unittest.mock import MagicMock

    from aniworld_plus.models.common import http

    monkeypatch.setattr(http, "_saved_login_fallbacks", {})
    monkeypatch.setenv("ANIWORLD_SERIENSTREAM_REMEMBER_TOKEN", "tok")
    response = MagicMock(status_code=200, is_redirect=False, headers={})
    session = MagicMock()
    session.__enter__.return_value.get.return_value = response
    monkeypatch.setattr(http, "new_http_session", lambda headers: session)
    with pytest.raises(http.CaptchaRequired):
        http.get_saved_login_player(
            "https://serienstream.to/r?t=1",
            host="serienstream.to",
            site_hosts=("serienstream.to",),
        )
    assert http.saved_login_fallbacks()["serienstream.to"]["count"] == 1


def test_a_parked_item_carries_the_time_it_was_parked(client, queue_item):
    """The bell treats a re-parked item as new by its time."""
    queue_id = queue_item("Solo Leveling", episodes=_episodes(2, "solo"))
    item = db.get_queue_item(queue_id)
    with db.session() as conn:
        conn.execute(
            "UPDATE download_queue SET created_at = '2026-01-01 00:00:00' WHERE id = ?",
            (queue_id,),
        )
    db.park_episodes(item, json.loads(item["episodes"]), whole_item=True)
    [event] = _events(client)
    assert event["id"] == f"parked:{queue_id}"
    assert not event["time"].startswith("2026-01-01")


# ---------------------------------------------------------------------------
# Read state, kept on the server
# ---------------------------------------------------------------------------
def test_mark_all_as_read_sticks_for_every_browser(client):
    _history_row("Frieren", "ok", "2026-12-20 10:00:00", queue_id=501)
    [event] = _events(client)
    assert event["read"] is False
    response = client.post("/api/notifications/read", json={"all": True})
    assert response.status_code == 200
    [event] = _events(client)
    assert event["read"] is True
    # A later download is new again
    _history_row("Dandadan", "ok", "2099-01-01 10:00:00", queue_id=502)
    fresh = {e["text"].split(":")[0]: e["read"] for e in _events(client)}
    assert sorted(fresh.values()) == [False, True]


def test_one_click_marks_only_that_event(client):
    _history_row("Frieren", "ok", "2026-12-20 10:00:00", queue_id=511)
    _history_row("Dandadan", "ok", "2026-12-20 11:00:00", queue_id=512)
    first, second = _events(client)
    key = api_notifications.read_key(first)
    client.post("/api/notifications/read", json={"keys": [key]})
    reads = {e["id"]: e["read"] for e in _events(client)}
    assert reads == {first["id"]: True, second["id"]: False}
